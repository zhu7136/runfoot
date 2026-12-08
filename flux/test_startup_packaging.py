"""Offline CPU packaging/entry tests. No Flux mutation, simulator import or GPU.

Build and installation writes go to a new fixture directory, not the source
workspace or the current Python environment. No dependency is downloaded.
"""
import ast,hashlib,json,os,shutil,subprocess,sys,unittest,uuid,zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
class StartupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.output=ROOT.parent/('startup-packaging-tests-'+uuid.uuid4().hex)
        cls.output.mkdir();cls.fixture=cls.output/'runfoot';cls.fixture.mkdir()
        for name in ['setup.py','pyproject.toml','train_feet10500.py']:
            shutil.copy2(ROOT/name,cls.fixture/name)
        for name in ['source/limx_rl_forge/limx_rl_forge','rsl_rl_lib/rsl_rl']:
            shutil.copytree(ROOT/name,cls.fixture/name,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        (cls.fixture/'flux').mkdir()
        shutil.copy2(ROOT/'flux/personal_bootstrap.py',cls.fixture/'flux/personal_bootstrap.py')
        cls.pinned_files=['flux/pilot.py','flux/feet_safety.py','flux/personal_bootstrap.py',
                         'source/limx_rl_forge/limx_rl_forge/assets/config/HU_D04_01.py']
        cls.original_hashes={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in cls.pinned_files}
        for n in ['metadata','wheel','editable','installed','tmp']: (cls.output/n).mkdir()
        script=('import json,sys;paths=list(sys.argv[1:]);from setuptools.build_meta import prepare_metadata_for_build_wheel,build_wheel,build_editable;'
                'print("METADATA",prepare_metadata_for_build_wheel(paths[0]));'
                'print("WHEEL",build_wheel(paths[1]));'
                'print("EDITABLE",build_editable(paths[2]))')
        env=os.environ.copy();env['TMPDIR']=str(cls.output/'tmp');env['PIP_NO_INDEX']='1'
        p=subprocess.run([sys.executable,'-c',script,*[str(cls.output/n) for n in ['metadata','wheel','editable']]],
                         cwd=cls.fixture,env=env,capture_output=True,text=True,timeout=45)
        (cls.output/'build.log').write_text(p.stdout+'\n'+p.stderr)
        if p.returncode: raise RuntimeError('Offline build failed; see '+str(cls.output/'build.log'))
        cls.wheel=next((cls.output/'wheel').glob('*.whl'))
        p=subprocess.run([sys.executable,'-m','pip','install','--no-index','--no-deps','--no-build-isolation',
                          '--target',str(cls.output/'installed'),str(cls.wheel)],cwd=cls.fixture,
                          env=env,capture_output=True,text=True,timeout=35)
        (cls.output/'install.log').write_text(p.stdout+'\n'+p.stderr)
        if p.returncode: raise RuntimeError('Offline isolated-target installation failed; see '+str(cls.output/'install.log'))
        print('CPU fixture:',cls.output,flush=True)
    def launch(self,cwd,*args):
        return subprocess.run([sys.executable,str(self.fixture/'train_feet10500.py'),*args],cwd=cwd,
                              capture_output=True,text=True,timeout=10)
    def test_root_metadata_is_named(self):
        metadata=list((self.output/'metadata').glob('*.dist-info/METADATA'))
        self.assertEqual(len(metadata),1)
        self.assertIn('Name: flux-feet10500-workspace',metadata[0].read_text())
    def test_wheel_contains_both_explicit_packages(self):
        with zipfile.ZipFile(self.wheel) as z:
            names=z.namelist()
        self.assertIn('limx_rl_forge/__init__.py',names)
        self.assertIn('limx_rl_forge/assets/config/HU_D04_01.py',names)
        self.assertIn('rsl_rl/runners/on_policy_runner.py',names)
        self.assertGreater(len([n for n in names if n.endswith('.py')]),20)
    def test_wheel_excludes_models_inputs_and_outputs(self):
        with zipfile.ZipFile(self.wheel) as z: names=z.namelist()
        self.assertFalse(any(n.endswith(('.pt','.bin','.tar.gz','.usd','.usdc')) for n in names))
        self.assertFalse(any(n.startswith(('flux/','outputs/','source/')) for n in names))
    def test_no_automatic_runtime_dependency_upgrade(self):
        with zipfile.ZipFile(self.wheel) as z:
            text=z.read(next(n for n in z.namelist() if n.endswith('.dist-info/METADATA'))).decode()
        self.assertNotIn('Requires-Dist:',text)
    def test_editable_wheel_builds(self):
        self.assertEqual(len(list((self.output/'editable').glob('*.whl'))),1)
    def test_offline_installed_package_locations(self):
        code=('from importlib.machinery import PathFinder;import sys;'
              'a=PathFinder.find_spec("limx_rl_forge",[sys.argv[1]]);'
              'b=PathFinder.find_spec("rsl_rl",[sys.argv[1]]);'
              'assert a is not None and b is not None;print("Both package specs found without importing Isaac/Torch")')
        p=subprocess.run([sys.executable,'-c',code,str(self.output/'installed')],capture_output=True,text=True,timeout=10)
        self.assertEqual(p.returncode,0,p.stderr)
    def test_root_entrypoint_help_from_three_directories(self):
        for cwd in [self.fixture,self.fixture/'flux',self.output]:
            with self.subTest(cwd=str(cwd)):
                p=self.launch(cwd,'--help');self.assertEqual(p.returncode,0,p.stderr)
                self.assertIn('--expected-commit',p.stdout)
    def test_root_entrypoint_rejects_downscale(self):
        p=self.launch(self.fixture,'--expected-commit','a'*40,'--task-id','TASK_20261208_999','--num-envs','256')
        self.assertEqual(p.returncode,2)
    def test_root_entrypoint_rejects_task_traversal(self):
        p=self.launch(self.fixture,'--expected-commit','a'*40,'--task-id','../../escape')
        self.assertNotEqual(p.returncode,0);self.assertIn('Invalid task identity',p.stderr)
    def test_training_and_input_logic_not_changed_by_build(self):
        for name,digest in self.original_hashes.items():
            self.assertEqual(hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),digest,name)
    def test_original_training_bounds_still_consumed(self):
        personal=(ROOT/'flux/personal_bootstrap.py').read_text();pilot=(ROOT/'flux/pilot.py').read_text()
        for text in ['DEADLINE=START+2400','signal.alarm(2400)',"'--num-envs',str(a.num_envs)","'--output-dir',str(out)"]:
            self.assertIn(text,personal)
        self.assertIn('time.time()+1500',pilot);self.assertIn('num_learning_iterations=500',pilot)
    def test_root_setup_does_not_import_runtime(self):
        tree=ast.parse((ROOT/'setup.py').read_text())
        imports=[n.module for n in ast.walk(tree) if isinstance(n,ast.ImportFrom)]
        imports += [a.name for n in ast.walk(tree) if isinstance(n,ast.Import) for a in n.names]
        self.assertEqual(imports,['setuptools'])

if __name__=='__main__': unittest.main(verbosity=2)
