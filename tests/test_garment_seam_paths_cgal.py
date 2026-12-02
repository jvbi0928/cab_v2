"""Real CGAL checks; also executable with the isolated geometry interpreter.

Run: /path/to/geometry/python -B tests/test_garment_seam_paths_cgal.py -v
These tests are skipped, not counted as native passes, without CGAL.
"""
import importlib.util
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@unittest.skipUnless(importlib.util.find_spec('CGAL'), 'requires real CGAL geometry worker')
class NativeSeamPaths(unittest.TestCase):
    def setUp(self):
        import numpy as np
        from clothbenchagent.garment_seam_paths import SeamPathQuery
        self.np = np
        self.vertices = np.array([[x, y, z] for z in (-1., 1.)
                                  for y in (-1., 1.) for x in (-1., 1.)])
        self.faces = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5],
                               [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6],
                               [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])
        self.query = SeamPathQuery(self.vertices, self.faces)

    def test_weighted_target_not_unconditionally_both_edge_endpoints(self):
        p = [[-2., 0., 0.], [2., 0., 0.], [-2., 2., 0.]]
        self.assertEqual(self.query.blocked(p, [[0, 1, 2, 0.]]), [0])
        self.assertEqual(self.query.blocked(p, [[0, 1, 2, 1.]]), [])
        self.assertEqual(self.query.blocked(p, [[0, 1, 2, .25]]), [0])

    def test_disjoint_surface_contact_and_zero_length(self):
        self.assertEqual(self.query.blocked([[-2., 2., 0.], [2., 2., 0.],
                                             [2., 3., 0.]], [[0, 1, 2, 0.]]), [])
        self.assertEqual(self.query.blocked([[-2., 0., 0.], [-1., 0., 0.],
                                             [-1., .2, 0.]], [[0, 1, 2, 0.]]), [0])
        self.assertEqual(self.query.blocked([[-2., 0., 0.], [-2., 0., 0.],
                                             [-2., .2, 0.]], [[0, 1, 2, 0.]]), [])

    def test_not_a_solid_containment_certificate(self):
        # Both endpoints inside: no surface crossing, still NOT a safe solid pose.
        p = [[-.2, 0., 0.], [.2, 0., 0.], [.2, .1, 0.]]
        self.assertEqual(self.query.blocked(p, [[0, 1, 2, 0.]]), [])

    def test_independent_garments_are_not_excluded_from_cloth_collision(self):
        from tools.audit_cipc_sewing import intersections
        # Two independent garment triangles crossing outside the body. No seam
        # connects them, so garment labels cannot hide their intersection.
        v=[[3.,0.,0.],[5.,0.,0.],[4.,2.,0.],
           [4.,.5,-1.],[4.,.5,1.],[4.,1.5,0.]]
        result=intersections(v,[[0,1,2],[3,4,5]],self.vertices,self.faces)
        self.assertEqual(result['body_triangle_intersections'],0)
        self.assertEqual(result['nonadjacent_cloth_intersections'],1)
        self.assertEqual(result['closed_seam_logical_adjacencies'],0)

    def test_coplanar_initial_paper_separation_preserves_shape_and_bounds(self):
        from clothbenchagent.garment_placement import separate_coplanar_papers
        from tools.audit_cipc_sewing import intersections
        np=self.np
        first=np.array([[3.,0.,0.],[4.,0.,0.],[4.,1.,0.],[3.,1.,0.]])
        v=np.vstack((first,first+[.8,0.,0.]))
        panels=[dict(name='first',vertex_start=0,vertex_count=4),dict(name='second',vertex_start=4,vertex_count=4)]
        faces=[[0,1,2],[0,2,3],[4,5,6],[4,6,7]]
        geometry=lambda q:intersections(q,faces,self.vertices,self.faces)
        moved,report=separate_coplanar_papers(v,panels,geometry,.01,.2)
        self.assertGreater(report['initial_geometry']['nonadjacent_cloth_intersections'],0)
        self.assertEqual(report['final_geometry']['nonadjacent_cloth_intersections'],0)
        self.assertEqual(report['final_geometry']['body_triangle_intersections'],0)
        for i in (0,4):np.testing.assert_allclose(moved[i:i+4]-moved[i],v[i:i+4]-v[i],atol=1e-12)
        self.assertLessEqual(report['maximum_applied_translation_m'],.2)
        unchanged,blocked=separate_coplanar_papers(v,panels,geometry,.01,.01)
        np.testing.assert_array_equal(unchanged,v)
        self.assertEqual(blocked['status'],'UNRESOLVED_INITIAL_PAPER_OVERLAP')
        # A later deformed cloth is never a planar-initialization candidate.
        v[0,2]=.1
        with self.assertRaises(ValueError):separate_coplanar_papers(v,panels,geometry,.01,.2)

    def test_export_rounding_cannot_hide_nearly_coplanar_overlap(self):
        from tools.audit_cipc_sewing import initial_serialization_geometry
        from clothbenchagent.garment_placement import separate_coplanar_papers
        np=self.np
        first=np.array([[3.,0.,.2],[4.,0.,.2],[4.,1.,.2],[3.,1.,.2]])
        v=np.vstack((first,first+[.8,0.,1e-10]))
        faces=[[0,1,2],[0,2,3],[4,5,6],[4,6,7]]
        query=lambda q:initial_serialization_geometry(q,faces,self.vertices,self.faces,(),'.6e')
        initial=query(v)
        self.assertEqual(initial['native_coordinates']['nonadjacent_cloth_intersections'],0)
        self.assertGreater(initial['serialized_coordinates']['nonadjacent_cloth_intersections'],0)
        panels=[dict(name='first',vertex_start=0,vertex_count=4),dict(name='second',vertex_start=4,vertex_count=4)]
        moved,report=separate_coplanar_papers(v,panels,query,.01,.2)
        self.assertEqual(report['final_geometry']['nonadjacent_cloth_intersections'],0)
        self.assertEqual(report['final_geometry']['body_triangle_intersections'],0)

    def test_early_collision_rejection_is_not_partial_acceptance(self):
        from tools.audit_cipc_sewing import intersections,initial_serialization_geometry
        v=[[3.,0.,0.],[5.,0.,0.],[4.,2.,0.],[4.,.5,-1.],[4.,.5,1.],[4.,1.5,0.]]
        faces=[[0,1,2],[3,4,5]]
        quick=intersections(v,faces,self.vertices,self.faces,stop_after_first=True)
        full=intersections(v,faces,self.vertices,self.faces)
        self.assertGreater(quick['nonadjacent_cloth_intersections'],0)
        self.assertLessEqual(quick['nonadjacent_cloth_intersections'],full['nonadjacent_cloth_intersections'])
        self.assertFalse(quick['complete_scan']);self.assertTrue(quick['counts_are_lower_bounds'])
        v[3:]=[[6.,0.,0.],[7.,0.,0.],[6.,1.,0.]]
        clear=initial_serialization_geometry(v,faces,self.vertices,self.faces,(),'.6e',stop_after_first=True)
        for key in ('native_coordinates','serialized_coordinates'):
            self.assertTrue(clear[key]['complete_scan'])
            self.assertFalse(clear[key]['counts_are_lower_bounds'])
        self.assertEqual(clear['nonadjacent_cloth_intersections'],0)

    def test_rotation_translation_does_not_change_query(self):
        from clothbenchagent.garment_seam_paths import SeamPathQuery
        np = self.np
        p = np.array([[-2., 0., 0.], [2., 0., 0.], [-2., 2., 0.]])
        r = np.array([[0., -1., 0.], [1., 0., 0.], [0., 0., 1.]])
        shift = np.array([11., -7., 3.])
        q = SeamPathQuery(self.vertices @ r.T + shift, self.faces)
        c = [[0, 1, 2, 0.], [0, 1, 2, 1.], [0, 1, 2, .25]]
        self.assertEqual(q.blocked(p @ r.T + shift, c), self.query.blocked(p, c))

    def test_incremental_route_uses_real_collision_queries(self):
        from clothbenchagent.garment_seam_paths import route_initial_seams
        from tools.audit_cipc_sewing import intersections
        np=self.np
        first=np.array([[-2.,-.2,-.3],[-2.,.2,-.3],[-2.,.2,.3],[-2.,-.2,.3]])
        v=np.vstack((first,first+[4.,0.,0.]))
        panels=[dict(name='a',vertex_start=0,vertex_count=4),dict(name='b',vertex_start=4,vertex_count=4)]
        faces=[[0,1,2],[0,2,3],[4,5,6],[4,6,7]];constraints=[[0,4,5,0.],[1,5,6,0.]]
        geometry=lambda q:intersections(q,faces,self.vertices,self.faces)
        moved,report=route_initial_seams(v,panels,constraints,self.query,geometry,.1,1.5,
            max_rounds=16,strategy='short-step-shells-v2')
        self.assertEqual(report['termination'],'clear')
        self.assertEqual(report['final_blocked'],[])
        self.assertEqual(geometry(moved)['body_triangle_intersections'],0)
        self.assertEqual(geometry(moved)['nonadjacent_cloth_intersections'],0)
        self.assertLessEqual(report['geometry_checks'],24)

    def test_invalid_inputs_fail_closed(self):
        from clothbenchagent.garment_seam_paths import SeamPathQuery
        p = [[-2., 0., 0.], [2., 0., 0.], [-2., 2., 0.]]
        for c in ([[0, 1, 2, float('nan')]], [[0, 1, 2, 1.1]],
                  [[0, 1, 3, 0.]], [[False, 1, 2, 0.]], [[0, 1, 2]]):
            with self.subTest(constraints=c), self.assertRaises(ValueError):
                self.query.blocked(p, c)
        bad = self.vertices.copy(); bad[0, 0] = float('nan')
        with self.assertRaises(ValueError):
            SeamPathQuery(bad, self.faces)
        with self.assertRaises(ValueError):
            SeamPathQuery(self.vertices, self.faces + .1)

    def test_routing_with_real_body_and_cloth_intersection_checks(self):
        from clothbenchagent.garment_seam_paths import route_initial_seams
        from tools.audit_cipc_sewing import intersections
        np = self.np
        first = np.array([[-2., -.2, -.3], [-2., .2, -.3],
                          [-2., .2, .3], [-2., -.2, .3]])
        p = np.vstack((first, first + [4., 0., 0.]))
        panels = [dict(name='one', vertex_start=0, vertex_count=4),
                  dict(name='two', vertex_start=4, vertex_count=4)]
        seams = [[0, 4, 5, 0.], [1, 5, 6, 0.]]
        faces = [[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]]
        geometry = lambda points: intersections(points, faces, self.vertices, self.faces)
        moved, report = route_initial_seams(p, panels, seams, self.query, geometry, .1, 1.5)
        self.assertEqual(report['initial_blocked'], [0, 1])
        self.assertEqual(report['final_blocked'], [])
        self.assertEqual(report['status'], 'INITIAL_STRAIGHT_PATHS_CLEAR')
        self.assertGreater(report['geometry_checks'], 0)
        self.assertEqual(geometry(moved)['body_triangle_intersections'], 0)
        self.assertEqual(geometry(moved)['nonadjacent_cloth_intersections'], 0)
        np.testing.assert_allclose(moved[4:] - moved[:4], p[4:] - p[:4], atol=1e-12)
        for i in (0, 4):
            np.testing.assert_allclose(moved[i:i+4] - moved[i], p[i:i+4] - p[i], atol=1e-12)
        self.assertLessEqual(float(np.linalg.norm(moved[0] - p[0])), 1.5 + 1e-12)


if __name__ == '__main__':
    unittest.main()
