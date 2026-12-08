import math,unittest
import torch
from feet_safety import box_gap,clearance_cost,crossover_cost,pair_force_cost,rotation_wxyz

class FeetSafetyTests(unittest.TestCase):
    def setUp(self):
        self.half=torch.tensor([[.13,.047,.01],[.13,.047,.01]])
        self.rot=torch.eye(3).repeat(1,2,1,1)
    def gap(self,offset):
        return box_gap(torch.tensor([[[0.,0.,0.],offset]]),self.rot,self.half)
    def test_lateral_gap(self): self.assertAlmostEqual(float(self.gap([0.,.15,0.])),.056,places=6)
    def test_touching(self): self.assertAlmostEqual(float(self.gap([0.,.094,0.])),0.,places=6)
    def test_overlap(self): self.assertAlmostEqual(float(self.gap([0.,.084,0.])),-.01,places=6)
    def test_vertical_separation_not_collision(self): self.assertGreater(float(self.gap([0.,0.,.2])),.17)
    def test_fore_aft_separation_not_collision(self): self.assertGreater(float(self.gap([.5,0.,0.])),.23)
    def test_parallel_axes_finite(self): self.assertTrue(torch.isfinite(self.gap([0.,0.,0.])).all())
    def test_symmetry(self):
        c=torch.tensor([[[.03,.11,.02],[-.1,0.,0.]]])
        self.assertTrue(torch.allclose(box_gap(c,self.rot,self.half),box_gap(c.flip(1),self.rot,self.half)))
    def test_rotation_invariance(self):
        c=torch.tensor([[[0.,.15,0.],[.03,0.,0.]]])
        r=rotation_wxyz(torch.tensor([[math.cos(.31),0.,0.,math.sin(.31)]]))
        cr=torch.einsum('nij,nfj->nfi',r,c)
        rr=r[:,None]@self.rot
        self.assertTrue(torch.allclose(box_gap(c,self.rot,self.half),box_gap(cr,rr,self.half),atol=1e-6))
    def test_global_translation_invariance(self):
        c=torch.tensor([[[0.,.15,0.],[0.,0.,0.]]])
        self.assertTrue(torch.allclose(box_gap(c,self.rot,self.half),box_gap(c+3.,self.rot,self.half),atol=1e-6))
    def test_clearance_zero_outside_margin(self): self.assertEqual(float(clearance_cost(torch.tensor([.03]))),0.)
    def test_clearance_not_wide_stance_reward(self): self.assertEqual(float(clearance_cost(torch.tensor([.5]))),0.)
    def test_clearance_monotonic(self):
        c=clearance_cost(torch.tensor([.025,.01,0.,-.01]));self.assertTrue((c[1:]>c[:-1]).all())
    def test_clearance_capped(self): self.assertEqual(float(clearance_cost(torch.tensor([-10.]))),9.)
    def test_crossover_straight_only(self):
        x=torch.tensor([[0.,-.04,0.]]).repeat(3,1)
        cmd=torch.tensor([[2.5,0.,0.],[2.5,.3,0.],[2.5,0.,.5]])
        c=crossover_cost(x,cmd);self.assertGreater(c[0],0);self.assertEqual(c[1],0);self.assertEqual(c[2],0)
    def test_correct_left_right_no_penalty(self):
        self.assertEqual(crossover_cost(torch.tensor([[0.,.1,0.]]),torch.tensor([[2.5,0.,0.]])),0)
    def test_no_reverse_walking_crossover_penalty(self):
        self.assertEqual(crossover_cost(torch.tensor([[0.,-.1,0.]]),torch.tensor([[-.5,0.,0.]])),0)
    def test_pair_zero_ignores_ground_load(self):
        # Pair-filtered matrix remains zero even if unrelated ground reaction is high.
        cost,force=pair_force_cost(torch.zeros(4,1,1,3));self.assertEqual(float(cost.sum()),0);self.assertEqual(float(force.sum()),0)
    def test_pair_contact_detected(self):
        cost,force=pair_force_cost(torch.tensor([[[[50.,0.,0.]]]]));self.assertGreater(float(cost),0);self.assertEqual(float(force),50.)
    def test_pair_threshold(self):
        self.assertEqual(float(pair_force_cost(torch.tensor([[[[.5,0.,0.]]]]))[0]),0.)
    def test_reject_net_force_vector(self):
        with self.assertRaises(RuntimeError): pair_force_cost(torch.zeros(4,2,3))
    def test_reject_missing_filter(self):
        with self.assertRaises(RuntimeError): pair_force_cost(None)
    def test_zero_quaternion_is_finite(self): self.assertTrue(torch.isfinite(rotation_wxyz(torch.zeros(1,4))).all())
    def test_gradients_finite(self):
        x=torch.tensor([.01],requires_grad=True);clearance_cost(x).sum().backward();self.assertTrue(torch.isfinite(x.grad).all())
    def test_box_batch(self):
        c=torch.tensor([[[0.,.15,0.],[0.,0.,0.]]]).repeat(256,1,1)
        gaps=box_gap(c,self.rot.repeat(256,1,1,1),self.half)
        self.assertEqual(gaps.shape,(256,));self.assertTrue(torch.isfinite(gaps).all())

if __name__=='__main__': unittest.main(verbosity=2)