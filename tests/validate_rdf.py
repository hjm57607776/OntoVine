"""Optional offline validation of the JSON-LD export. Requires pyshacl and rdflib."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
from team_memory import semantics
from rdflib import Graph, Namespace, RDF, RDFS, OWL, BNode, Literal
from rdflib.namespace import SH
from pyshacl import validate
from team_memory.team import Team, Originals

def verify():
    with TemporaryDirectory() as tmp:
        t=Team(Path(tmp)/'sample.db',Originals())
        t.record(example=True)
        doc=t.export()
        data=Graph().parse(data=json.dumps(doc),format='json-ld')
        ns=Namespace('urn:team-memory:')
        ontology=t.describe()
        assert {ns[k] for k in [*ontology['concepts'],'ConditionalMethod','Comparison']} <= set(data.subjects(RDF.type,OWL.Class))
        shapes=Graph()
        for r in ontology['relations']:
            pred=ns[r]
            assert (pred,RDF.type,OWL.ObjectProperty) in data
            for side,arc in ((SH.targetSubjectsOf,RDFS.domain),(SH.targetObjectsOf,RDFS.range)):
                shape=BNode()
                shapes.add((shape,RDF.type,SH.NodeShape))
                shapes.add((shape,side,pred))
                shapes.add((shape,SH['class'],data.value(pred,arc)))
        def passed():return validate(data,shacl_graph=shapes,inference='none')[0]
        assert passed()
        source,_,target=next(data.triples((None,ns.uses,None)))
        data.add((target,ns.uses,source))
        assert not passed()
        print('JSON-LD parse OK, OWL vocabulary OK, all endpoint shapes passed. Reversed edge rejected.')
if __name__=='__main__': verify()
