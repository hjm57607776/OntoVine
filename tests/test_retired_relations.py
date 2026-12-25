"""Retirement removes live evidence; historical reads retain source and role checks."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from benchmarks.terra66_ontology_lab import Lab, copy_sources
from team_memory.semantics import M, Graph, RDF, RDFS, Literal, OWL, SH, compile_graph, enforce
from team_memory.team import Team, Originals, Missing
from team_memory.research import Research
from team_memory.library import Library
from tests.test_continuity import approve


class RetiredRules(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        copy_sources(root)
        self.lab=Lab(root,'records',[])
        self.t=self.lab.team
        self.peer=Team(self.t.path,Originals(root,'newcomer'))
        self.read=Research(Library(root/'other.sqlite'),self.t)

    def graph(self,v=None):
        return Graph().parse(data=json.dumps(self.t.export(v)),format='json-ld')

    def retire(self,k):
        self.lab.change('relations','disable',key=k)

    def test_symmetric_edge_hidden_and_restored_same_id(self):
        relation=self.lab.change('relations',label='相互校对',left='Collection',right='Collection',policy='symmetric')
        a,b=[self.lab.node('Collection',label,'P1') for label in ('甲','乙')]
        self.lab.link(relation,a,b)
        version=self.lab.version
        before=self.t.describe()
        inferred=['乙','相互校对','甲']
        self.assertIn(inferred,self.t.reason()['facts'])
        self.assertEqual(2,len(self.read.links(relation='相互校对')['items']))
        self.retire(relation)
        self.assertFalse(self.read.links(relation='相互校对')['items'])
        self.assertEqual(self.t.reason()['edges'],0)
        self.assertNotIn(inferred,self.t.reason()['facts'])
        self.assertIn(inferred,self.t.reason(version)['facts'])
        self.assertEqual(self.t.describe(version)['edges'],before['edges'])
        g=self.graph()
        self.assertIn((M[relation],OWL.deprecated,Literal(True)),g)
        self.assertNotIn((None,M[relation],None),g)
        self.assertNotIn((None,OWL.annotatedProperty,M[relation]),g)
        self.assertNotIn((M[relation],RDF.type,OWL.SymmetricProperty),g)
        self.assertNotIn((M[relation],RDFS.domain,None),g)
        self.assertIn((M[a],M[relation],M[b]),self.graph(version))
        # Even a caller with old edge rows and the current schema gets no retired predicates.
        mixed=dict(self.t.describe(),edges=before['edges'])
        projected,shapes=compile_graph(mixed,self.t.orig.read)
        self.assertNotIn((None,M[relation],None),projected)
        self.assertNotIn((None,SH.targetSubjectsOf,M[relation]),shapes)
        self.lab.change('relations','enable',key=relation)
        self.assertEqual(self.t.describe()['edges'],before['edges'])
        self.assertIn(inferred,self.t.reason()['facts'])
        self.assertNotIn(inferred,self.t.reason(version+1)['facts'])

    def test_transitive_projection_and_independent_links(self):
        rel=self.lab.change('relations',label='包含步骤',left='Collection',right='Collection',policy='transitive')
        independent=self.lab.change('relations',label='互相参照',left='Collection',right='Collection',policy='symmetric')
        a,b,c=[self.lab.node('Collection',s,'A') for s in ('一','二','三')]
        self.lab.link(rel,a,b)
        self.lab.link(rel,b,c)
        self.lab.link(independent,a,c)
        self.assertIn(['一','包含步骤','三'],self.t.reason()['facts'])
        self.retire(rel)
        facts=self.t.reason()['facts']
        self.assertNotIn(['一','包含步骤','三'],facts)
        self.assertIn(['三','互相参照','一'],facts)
        self.assertEqual(self.t.reason()['edges'],1)

    def test_builtins_stop_downstream_but_other_rules_survive(self):
        approve(self.t)
        for k in ['uses','learnedFrom','suggests','requires','reviews']:
            with self.subTest(relation=k):
                self.assertEqual(2,len(self.peer.find()['hits']))
                self.retire(k)
                g,h=self.lab.graphs()
                enforce(g,h)
                self.assertNotIn((None,M[k],None),g)
                self.assertNotIn((None,OWL.inverseOf,M[k]),g)
                self.assertNotIn((None,OWL.onProperty,M[k]),g)
                self.assertNotIn((None,SH.path,M[k]),h)
                facts=self.t.reason()['facts']
                if k in ('uses','learnedFrom','suggests'):
                    self.assertNotIn((M.traceMaterial,OWL.propertyChainAxiom,None),g)
                    self.assertFalse(any(p=='可追溯到材料' for _,p,_ in facts))
                if k=='requires':
                    self.assertFalse(any(y=='带有适用条件的方法' for _,_,y in facts))
                    self.assertTrue(any(p=='被使用于' for _,p,_ in facts))
                self.assertFalse(self.peer.find()['hits'])
                self.assertFalse(self.t.find()['hits'])
                self.assertFalse(self.peer.check('B')['items'])
                self.lab.change('relations','enable',key=k)
        self.assertEqual(2,len(self.peer.find()['hits']))

    def test_permissions_and_original_integrity(self):
        self.lab.node('Material','材料甲','A')
        version=self.lab.version
        self.retire('uses')
        for v in (None,version):
            for method in [self.peer.describe,self.peer.reason,self.peer.export]:
                with self.assertRaises(Missing):method(v)
        original=self.t.orig.root/self.t.orig.record('A')['path']
        original.write_bytes(original.read_bytes()+b'x')
        for v in (None,version):
            for method in [self.t.reason,self.t.export]:
                with self.assertRaises(ValueError):method(v)
        with self.assertRaises(ValueError):self.read.links()

    def test_approval_while_disabled_cannot_silently_take_effect_later(self):
        self.t.record(example=True)
        mid=self.t.desk()['cases'][0]['methods'][0]['id']
        self.retire('learnedFrom')
        with self.assertRaisesRegex(ValueError,'已停用'):
            self.t.decide(mid,1,'通过',True)
        self.lab.change('relations','enable',key='learnedFrom')
        self.assertFalse(self.t.find()['hits'])
        self.t.decide(mid,1,'通过',True)
        self.assertEqual(1,len(self.t.find()['hits']))

    def test_parent_class_pauses_affected_relation(self):
        parent=self.lab.change(label='仿真研究',parent='Collection')
        child=self.lab.change(label='粘性流研究',parent=parent)
        rel=self.lab.change('relations',label='同步核查',left=child,right=child,policy='symmetric')
        a,b=[self.lab.node(child,s,'A') for s in ('文献','计算')]
        self.lab.link(rel,a,b)
        v=self.lab.version
        self.lab.change(action='disable',key=parent)
        self.assertNotIn((M[a],M[rel],M[b]),self.graph())
        self.assertIn((M[a],M[rel],M[b]),self.graph(v))
        self.assertNotIn(['计算','同步核查','文献'],self.t.reason()['facts'])
        self.assertIn(['计算','同步核查','文献'],self.t.reason(v)['facts'])

    def test_cannot_add_unconditional_method_when_requirement_off(self):
        self.retire('requires')
        a=self.lab.node('Experience','经验','P1')
        b=self.lab.node('Method','做法','P1')
        with self.assertRaisesRegex(ValueError,'适用条件关系已停用'):
            self.lab.link('suggests',a,b)
        self.lab.change('relations','enable',key='requires')
        with self.assertRaisesRegex(ValueError,'必须明确'):
            self.lab.link('suggests',a,b)
