"""Local RDF projection. Validate asserted facts before inference. Never infer access."""
import json, re, sys
from pathlib import Path
from threading import RLock
runtime=Path(__file__).resolve().parents[1]/'.runtime'
if sys.prefix == sys.base_prefix and runtime.is_dir():sys.path.insert(0,str(runtime))
from rdflib import Graph, Namespace, RDF, RDFS, OWL, BNode, Literal, XSD
from rdflib.namespace import SH, SKOS, PROV
from rdflib.collection import Collection
from pyshacl import validate
from owlrl import DeductiveClosure, OWLRL_Semantics

M=Namespace('urn:team-memory:')
LOCK=RLock()  # pySHACL and owlrl temporarily change process-wide literal handling.
CONTEXT={k:str(ns) for k,ns in [('m',M),('owl',OWL),('rdf',RDF),('rdfs',RDFS),
         ('xsd',XSD),('prov',PROV),('skos',SKOS)]}
BATCH={'A':'A','A-CL':'A','A-01':'A','R-01':'A','B':'B','B-CL':'B'}
POLICY={'batch':'Material','simulation':'Material','compare':'Activity'}
KINDS={'symmetric':OWL.SymmetricProperty,'transitive':OWL.TransitiveProperty}

def ancestors(sc,k):
    while k:
        yield k
        k=sc['concepts'][k]['parent']

def active_class(sc,key):
    return all(sc['concepts'][k]['active'] for k in ancestors(sc,key))

def active_relation(sc,key):
    item=sc['relations'].get(key)
    return bool(item and item['active'] and all(active_class(sc,item[s]) for s in ('left','right')))

def active_projection(sc):
    """Filter before reasoning, not after closure. Historical snapshots use their own schema."""
    allowed={k for k in sc['relations'] if active_relation(sc,k)}
    inactive={n['id'] for n in sc['nodes'] if not active_class(sc,n['kind'])}
    edges=[e for e in sc['edges'] if e['kind'] in allowed and
           e['a'] not in inactive and e['b'] not in inactive]
    reports=[r for r in sc.get('reports',[]) if 'learnedFrom' in allowed
             and r['activity'] not in inactive and active_class(sc,'Material')]
    return dict(sc,edges=edges,reports=reports)

def compile_graph(sc,reader):
    sc=active_projection(sc)
    g,h=Graph(),Graph()
    for name,ns in CONTEXT.items():g.bind(name,ns)
    def put(s,p,o):g.add((s,p,o))
    def shape(target):
        s=BNode()
        h.add((s,RDF.type,SH.NodeShape))
        h.add((s,SH.targetClass,target))
        return s
    def required(cls,p,datatype,reason,positive=False):
        r=BNode()
        put(cls,RDFS.subClassOf,r)
        put(r,RDF.type,OWL.Restriction)
        put(r,OWL.onProperty,p)
        put(r,OWL.cardinality,Literal(1,datatype=XSD.nonNegativeInteger))
        prop=BNode()
        h.add((shape(cls),SH.property,prop))
        for pred,value in [(SH.path,p),(SH.minCount,Literal(1)),(SH.maxCount,Literal(1)),
                           (SH.datatype,datatype),(SH.message,Literal(reason))]:
            h.add((prop,pred,value))
        if positive:h.add((prop,SH.minExclusive,Literal(0)))
        else:h.add((prop,SH.minLength,Literal(1)))
    def seq(items):
        head=BNode()
        Collection(g,head,items)
        return head
    put(M.ontology,RDF.type,OWL.Ontology)
    put(M.ontology,OWL.versionIRI,M['schema/'+str(sc['v'])])
    for c in [PROV.Activity,PROV.Entity,M.ConditionalMethod,M.Comparison]:
        put(c,RDF.type,OWL.Class)
    put(M.Comparison,RDFS.subClassOf,M.Activity)
    put(M.Material,RDFS.subClassOf,PROV.Entity)
    put(M.Activity,RDFS.subClassOf,PROV.Activity)
    for p in [SKOS.altLabel,M.schemaVersion,M.originalTerm,M.edgeId,M.methodVersion,M.reviewVersion,M.reviewStatus]:
        put(p,RDF.type,OWL.AnnotationProperty)
    for p,dt in [(M.sourcePointer,XSD.string),(M.batch,XSD.string),(M.nuSI,XSD.decimal)]:
        put(p,RDF.type,OWL.DatatypeProperty)
        put(p,RDFS.range,dt)
    required(M.Material,M.sourcePointer,XSD.string,'材料及所有子类都必须有一条可核对的版本出处。')
    for group,typ in [('concepts',OWL.Class),('relations',OWL.ObjectProperty)]:
        for key,item in sc[group].items():
            k=M[key]
            put(k,RDF.type,typ)
            put(k,RDFS.label,Literal(item['label']))
            if item['description']:put(k,RDFS.comment,Literal(item['description']))
            for name in item.get('aliases',[]):put(k,SKOS.altLabel,Literal(name))
            if not item['active']:put(k,OWL.deprecated,Literal(True))
            if item.get('parent'):put(k,RDFS.subClassOf,M[item['parent']])
            policy=item.get('policy')
            if policy=='batch':required(k,M.batch,XSD.string,'工况材料需有明确批次，请核对本批原件。')
            if policy=='simulation':
                required(k,M.nuSI,XSD.decimal,'仿真工况须有正的运动黏度，单位 m²/s。请使用可核实的工况卡。',True)
            if policy=='compare':put(k,RDFS.subClassOf,M.Comparison)
            if group=='relations':
                # A deprecated annotation alone does not turn off any OWL rule.
                if not active_relation(sc,key):continue
                if policy in KINDS:put(k,RDF.type,KINDS[policy])
                for side,target,arc in [('left',SH.targetSubjectsOf,RDFS.domain),('right',SH.targetObjectsOf,RDFS.range)]:
                    cls=M[item[side]]
                    put(k,arc,cls)
                    s=BNode()
                    for p,o in [(RDF.type,SH.NodeShape),(target,k),(SH['class'],cls),
                                (SH.message,Literal('关系「'+item['label']+'」的端点分类不符合要求。'))]:
                        h.add((s,p,o))
                forward = 'Activity' in ancestors(sc,item['left']) and 'Material' in ancestors(sc,item['right'])
                reverse = 'Material' in ancestors(sc,item['left']) and 'Activity' in ancestors(sc,item['right'])
                if forward or reverse:
                    # Applies to new activity-to-material links too. Comparison is declared on the activity.
                    s,q=BNode(),BNode()
                    h.add((s,RDF.type,SH.NodeShape))
                    h.add((s,SH.targetSubjectsOf if forward else SH.targetObjectsOf,k))
                    # The focal node is the activity, irrespective of the recorded direction.
                    edge_pattern = f"$this <{k}> ?mat" if forward else f"?mat <{k}> $this"
                    h.add((s,SH.sparql,q))
                    h.add((q,SH.message,Literal('单批复核与所用材料的批次不同或缺失。跨批分析请另建明确的对比活动。')))
                    h.add((q,SH.select,Literal(f"""
                        SELECT $this WHERE {{
                          {edge_pattern} . ?mat <{M.batch}> ?target .
                          FILTER NOT EXISTS {{ $this a/<{RDFS.subClassOf}>* <{M.Comparison}> }}
                          FILTER NOT EXISTS {{ $this <{M.batch}> ?target }}
                        }}""")))
    for p in [PROV.used,M.usedBy,M.fromCase,M.traceMaterial]:put(p,RDF.type,OWL.ObjectProperty)
    if active_relation(sc,'uses'):
        put(M.uses,RDFS.subPropertyOf,PROV.used)
        put(M.usedBy,OWL.inverseOf,M.uses)
    if active_relation(sc,'suggests'):
        put(M.fromCase,OWL.inverseOf,M.suggests)
    if all(active_relation(sc,k) for k in ('suggests','learnedFrom','uses')):
        put(M.traceMaterial,OWL.propertyChainAxiom,seq([M.fromCase,M.learnedFrom,M.uses]))
    if active_relation(sc,'requires'):
        r,c=BNode(),BNode()
        put(r,RDF.type,OWL.Restriction)
        put(r,OWL.onProperty,M.requires)
        put(r,OWL.someValuesFrom,M.Condition)
        put(c,RDF.type,OWL.Class)
        put(c,OWL.intersectionOf,seq([M.Method,r]))
        put(M.ConditionalMethod,OWL.equivalentClass,c)
        if active_relation(sc,'suggests'):
            # Only managed strategies require an explicit condition.
            s,p=BNode(),BNode()
            for pred,val in [(RDF.type,SH.NodeShape),(SH.targetObjectsOf,M.suggests),(SH.property,p)]:
                h.add((s,pred,val))
            for pred,val in [(SH.path,M.requires),(SH.minCount,Literal(1)),(SH['class'],M.Condition),
                             (SH.message,Literal('案例提炼的方法必须明确列出适用条件。'))]:
                h.add((p,pred,val))
    nu={}
    for n in sc['nodes']:
        s=M[n['id']]
        put(s,RDF.type,M[n['kind']])
        put(s,RDF.type,OWL.NamedIndividual)
        put(s,RDFS.label,Literal(n['label']))
        put(s,M.schemaVersion,Literal(n['v']))
        put(s,M.originalTerm,Literal(n['term']))
        for key in ('methodVersion','reviewVersion','reviewStatus'):
            if key in n:put(s,M[key],Literal(n[key]))
        code=n['source'].split(' v')[0]
        if n['source']:put(s,M.sourcePointer,Literal(n['source'],datatype=XSD.string))
        batch=BATCH.get(code) or n.get('caseBatch')
        if batch:put(s,M.batch,Literal(batch,datatype=XSD.string))
        if any(sc['concepts'][a].get('policy')=='simulation' for a in ancestors(sc,n['kind'])) and code and code==batch:
            if n['source'] not in nu:
                lines=reader(code,int(n['source'].rsplit(' v',1)[1]))['lines']
                nu[n['source']]=re.search(r'ν＝(-?\d+(?:\.\d+)?) m²/s。',lines[2]) if len(lines)>2 else None
            match=nu[n['source']]
            if match:put(s,M.nuSI,Literal(match[1],datatype=XSD.decimal))
    for e in sc['edges']:
        a,p,b=M[e['a']],M[e['kind']],M[e['b']]
        put(a,p,b)
        x=BNode()
        for k,val in [(RDF.type,OWL.Axiom),(OWL.annotatedSource,a),(OWL.annotatedProperty,p),
                      (OWL.annotatedTarget,b),(M.edgeId,Literal(e['id'])),(M.schemaVersion,Literal(e['v'])),
                      (M.originalTerm,Literal(e['term']))]:
            put(x,k,val)
    if sc.get('reports'):
        put(M.Retelling,RDF.type,OWL.Class)
        put(M.Retelling,RDFS.subClassOf,M.Material)
        for k in (M.reportsOn,M.reportedIn):put(k,RDF.type,OWL.ObjectProperty)
        put(M.reportsOn,RDFS.domain,M.Retelling)
        put(M.reportsOn,RDFS.range,M.Activity)
        put(M.reportedIn,OWL.inverseOf,M.reportsOn)
        node=shape(M.Retelling);p=BNode()
        h.add((node,SH.property,p))
        for k,v in [(SH.path,M.reportsOn),(SH.minCount,Literal(1)),(SH.maxCount,Literal(1)),(SH['class'],M.Activity),
                    (SH.message,Literal('一条转述记录必须指向一次复核活动。'))]:
            h.add((p,k,v))
        for r in sc['reports']:
            s=M[r['id']]
            put(s,RDF.type,OWL.NamedIndividual)
            put(s,RDF.type,M.Retelling)
            put(s,RDFS.label,Literal(r['label']))
            put(s,M.sourcePointer,Literal(r['source'],datatype=XSD.string))
            put(s,M.reportsOn,M[r['activity']])
    return g,h

def enforce(g,h):
    with LOCK:
        ok,report,_=validate(g,shacl_graph=h,inference='none',advanced=False)
        if not ok:
            msgs=sorted(set(str(m) for m in report.objects(None,SH.resultMessage)))
            raise ValueError(' '.join(msgs) or '未通过本体数据校验。')

def export(sc,reader):
    with LOCK:
        g,_=compile_graph(sc,reader)
        return json.loads(g.serialize(format='json-ld',context=CONTEXT))

def inspect_rules(sc,reader):
    with LOCK:
        sc=active_projection(sc)
        g,h=compile_graph(sc,reader)
        enforce(g,h)
        names={M[n['id']]:n['label'] for n in sc['nodes']}
        names.update({M[r['id']]:r['label'] for r in sc.get('reports',[])})
        classes={M[k]:i['label'] for k,i in sc['concepts'].items()}
        classes.update({M.ConditionalMethod:'带有适用条件的方法',M.Comparison:'跨批对比活动'})
        relations={M.reportedIn:'另有同源转述',M.usedBy:'被使用于',M.fromCase:'提炼自',M.traceMaterial:'可追溯到材料'}
        relations.update({M[k]:r['label'] for k,r in sc['relations'].items()
                          if r.get('policy') in KINDS and active_relation(sc,k)})
        stated=set(g)
        DeductiveClosure(OWLRL_Semantics).expand(g)
        rows=[]
        for a,p,b in set(g)-stated:
            if a not in names:continue
            if p==RDF.type and b in classes:rows.append([names[a],'也属于',classes[b]])
            elif p in relations and b in names:rows.append([names[a],relations[p],names[b]])
        return dict(version=sc['v'],nodes=len(names),edges=len(sc['edges'])+len(sc.get('reports',[])),facts=sorted(rows))
