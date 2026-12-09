"""Offline startup fault injection; child processes are tiny CPU-only fixtures."""
import ast,contextlib,hashlib,importlib.util,io,json,subprocess,sys,time,unittest,uuid
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
TASK='TASK_20261209_999';COMMIT='a'*40

class PersonalStartupTests(unittest.TestCase):
    def setUp(self):
        self.work=ROOT.parent/('personal-startup-tests-'+uuid.uuid4().hex);self.work.mkdir()
        self.repo=self.work/'runfoot';(self.repo/'flux').mkdir(parents=True)
        self.input=self.work/'input.tar.gz';self.input.write_bytes(b'CPU fixture only, never model weights')
        self.outputs=self.work/'personal-output'
        spec=importlib.util.spec_from_file_location('startup_fixture',ROOT/'flux/personal_bootstrap.py')
        self.m=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.m)
        self.m.ROOT=self.repo;self.m.INPUT=self.input;self.m.OUTPUT_ROOT=self.outputs
        self.m.ARCHIVE_SHA=hashlib.sha256(self.input.read_bytes()).hexdigest()
    def child_script(self,mode='success'):
        code=("import sys,json,argparse\nfrom pathlib import Path\n"
              "p=argparse.ArgumentParser();p.add_argument('--output-dir');a,rest=p.parse_known_args()\n"
              "out=Path(a.output_dir)\n"
              "(out/'observed.json').write_text(json.dumps({'executable':sys.executable,'args':rest}))\n"
              "print(json.dumps({'event':'checkpoint_loaded'}),flush=True)\n")
        if mode=='success':code+="(out/'completion.json').write_text('{}')\n"
        elif mode=='failed':code+="raise SystemExit(7)\n"
        (self.repo/'flux/pilot.py').write_text(code)
    def fake_unpack(self,archive,destination):
        destination.mkdir(exist_ok=False);(destination/'humanoid-description').mkdir()
        return 200
    def invoke(self,revision=COMMIT,unpack=True,git_error=None):
        output=io.StringIO();real_popen=subprocess.Popen
        with contextlib.ExitStack() as stack:
            stack.enter_context(contextlib.redirect_stdout(output))
            stack.enter_context(patch.object(sys,'argv',['bootstrap','--expected-commit',COMMIT,'--task-id',TASK,'--num-envs','4096']))
            stack.enter_context(patch.object(self.m.signal,'alarm'));stack.enter_context(patch.object(self.m.signal,'signal'))
            git=stack.enter_context(patch.object(self.m.subprocess,'check_output',return_value=revision+'\n',side_effect=git_error))
            popen=stack.enter_context(patch.object(self.m.subprocess,'Popen',wraps=real_popen))
            if unpack:stack.enter_context(patch.object(self.m,'unpack_verified',side_effect=self.fake_unpack))
            rc=self.m.main()
        events=[json.loads(line) for line in output.getvalue().splitlines() if line.startswith('{')]
        return rc,events,popen.call_args_list,git.call_args_list
    def failure(self,events):return next(e for e in events if e['event']=='bootstrap_failed')
    def test_missing_input_diagnostic_before_any_output(self):
        self.m.INPUT=self.work/'missing.tar.gz'
        rc,events,calls,_=self.invoke()
        self.assertEqual(rc,1);self.assertEqual(events[0]['event'],'bootstrap_python_entered')
        self.assertEqual(self.failure(events)['failed_phase'],'input_access')
        self.assertFalse(self.outputs.exists());self.assertEqual(calls,[])
    def test_output_creation_failure_still_visible_on_stdout(self):
        self.outputs.write_text('not a directory')
        rc,events,calls,_=self.invoke()
        self.assertEqual(rc,1);self.assertEqual(self.failure(events)['failed_phase'],'output_creation')
        self.assertEqual(calls,[])
    def test_existing_output_is_not_overwritten(self):
        out=self.outputs/TASK;out.mkdir(parents=True);marker=out/'original';marker.write_text('preserve')
        rc,events,calls,_=self.invoke()
        self.assertEqual(rc,1);self.assertEqual(marker.read_text(),'preserve')
        self.assertEqual(sorted(p.name for p in out.iterdir()),['original'])
        self.assertEqual(self.failure(events)['error_type'],'FileExistsError');self.assertEqual(calls,[])
    def test_source_mismatch_fails_before_input_extraction(self):
        rc,events,calls,_=self.invoke(revision='b'*40)
        self.assertEqual(rc,1);self.assertEqual(self.failure(events)['failed_phase'],'source_verification')
        self.assertFalse((self.repo/'verified-personal-inputs').exists());self.assertEqual(calls,[])
    def test_git_failure_does_not_dump_arbitrary_output(self):
        error=subprocess.CalledProcessError(128,['git'],output='SENSITIVE_FAKE_VALUE',stderr='SENSITIVE_FAKE_VALUE')
        rc,events,calls,git=self.invoke(git_error=error)
        self.assertEqual(rc,1);self.assertNotIn('SENSITIVE_FAKE_VALUE',json.dumps(events))
        self.assertEqual(git[0].kwargs['stderr'],subprocess.DEVNULL);self.assertEqual(calls,[])
    def test_archive_failure_stops_before_child(self):
        rc,events,calls,_=self.invoke(unpack=False)
        self.assertEqual(rc,1);self.assertEqual(self.failure(events)['failed_phase'],'input_verification')
        self.assertEqual(calls,[])
    def test_current_interpreter_launches_cpu_fixture(self):
        self.child_script();rc,events,calls,_=self.invoke()
        self.assertEqual(rc,0);self.assertEqual(len(calls),1)
        command=calls[0].args[0];self.assertEqual(command[:3],[sys.executable,'-u',str(self.repo/'flux/pilot.py')])
        observed=json.loads((self.outputs/TASK/'observed.json').read_text())
        self.assertEqual(observed['executable'],sys.executable)
        self.assertIn('4096',observed['args']);self.assertIn('cuda:0',observed['args'])
        self.assertIn('training_child_starting',[e['event'] for e in events])
    def test_child_environment_explicit_source_paths_and_disabled_wandb(self):
        self.child_script();rc,_,calls,_=self.invoke();self.assertEqual(rc,0)
        env=calls[0].kwargs['env'];self.assertEqual(env['WANDB_MODE'],'disabled')
        self.assertEqual(env['PYTHONUNBUFFERED'],'1')
        self.assertTrue(env['PYTHONPATH'].startswith(str(self.repo/'source/limx_rl_forge')))
        self.assertTrue(calls[0].kwargs['start_new_session'])
    def test_child_failure_no_retry_no_interpreter_fallback(self):
        self.child_script('failed');rc,events,calls,_=self.invoke()
        self.assertEqual(rc,1);self.assertEqual(len(calls),1)
        state=json.loads((self.outputs/TASK/'worker-status.json').read_text())
        self.assertEqual(state['child_exit_code'],7);self.assertFalse(state['success'])
        self.assertIn('training_process_exited',[e['event'] for e in events])
    def test_zero_exit_without_completion_is_not_success(self):
        self.child_script('no-completion');rc,_,calls,_=self.invoke()
        self.assertEqual(rc,1);self.assertEqual(len(calls),1)
        self.assertFalse(json.loads((self.outputs/TASK/'worker-status.json').read_text())['success'])
    def test_diagnostic_file_failure_does_not_hide_stdout(self):
        out=self.work/'nonexistent-dir';stream=io.StringIO()
        with contextlib.redirect_stdout(stream):self.m.emit_event('stage_visible',out=out)
        lines=[json.loads(l) for l in stream.getvalue().splitlines()]
        self.assertEqual(lines[0]['event'],'stage_visible');self.assertEqual(lines[1]['event'],'diagnostic_write_failed')
    def test_first_stdout_precedes_argument_parsing(self):
        p=subprocess.run([sys.executable,str(ROOT/'train_feet10500.py'),'--help'],capture_output=True,text=True,timeout=10)
        self.assertEqual(p.returncode,0);lines=p.stdout.splitlines()
        self.assertEqual(json.loads(lines[0])['event'],'root_entry_started')
        self.assertEqual(json.loads(lines[1])['event'],'bootstrap_python_entered')
    def test_no_hardcoded_isaac_shell_launcher(self):
        text=(ROOT/'flux/personal_bootstrap.py').read_text()
        self.assertNotIn('python.sh',text);self.assertIn('launcher=sys.executable',text)
    def test_no_runtime_import_or_install_in_bootstrap(self):
        tree=ast.parse((ROOT/'flux/personal_bootstrap.py').read_text())
        imports=[n.module for n in ast.walk(tree) if isinstance(n,ast.ImportFrom)]
        imports += [a.name for n in ast.walk(tree) if isinstance(n,ast.Import) for a in n.names]
        self.assertFalse(set(imports)&{'torch','isaaclab','wandb','weave'})
        self.assertNotIn('pip install',(ROOT/'flux/personal_bootstrap.py').read_text())
    def test_training_limits_and_archive_identity_retained(self):
        text=(ROOT/'flux/personal_bootstrap.py').read_text();pilot=(ROOT/'flux/pilot.py').read_text()
        for token in ['DEADLINE=START+2400','signal.alarm(2400)','now>START+600','choices=[4096]',
                      '3c17260db38b9895f5fdc1fd2ecd17b8cb2937e120b1e3d2176a915b7221e72b',
                      '0b3857ecd95a59e720b56645081dbcf2e023fbf3ce977c80cdd6e63492893b5a']:
            self.assertIn(token,text)
        self.assertIn('time.time()+1500',pilot);self.assertIn('num_learning_iterations=500',pilot)

if __name__=='__main__':unittest.main(verbosity=2)