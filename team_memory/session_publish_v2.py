"""Exercise real local review stores in a disposable, single-question directory.

This is simulated review for a benchmark, not a publication endpoint. Checking
quoted spans, version pins and structural blockers does not establish the truth
of a generated sentence. The caller owns the temporary directory and documents.
"""
from pathlib import Path
import sqlite3

from team_memory.memory_cycle import ActiveDefinitions
from team_memory.memory_revision import RevisionStore
from team_memory.memory_store import MemoryStore
from team_memory.memory_taxonomy import Taxonomy


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _trace(atoms, index):
    """Check every exact quotation; retain locators only in the audit."""
    evidence = []
    for atom in atoms:
        refs = atom['原话依据']
        _require(refs, '缺少可核对的摘句')
        for ref in refs:
            source, version, position = ref['材料编号'], ref['版本'], ref['位置']
            left, right = ref['起'], ref['止']
            text = index.get((source, version, position))
            _require(text and type(left) is int and type(right) is int and
                     0 <= left < right <= len(text) and text[left:right] == ref['摘句'],
                     '本轮摘句与文档版本或位置不符')
            evidence.append(dict(atom=atom['编号'], source=source, version=version,
                                 position=position, start=left, end=right))
    _require(evidence, '没有可核对的原话')
    return evidence


def _audit(item, domain, index):
    judgment = domain == 'judgment'
    evidence = _trace(item['atoms' if judgment else 'evidence'], index)
    allow = item['can_accept'] is True and not item['blockers']
    return dict(domain=domain, id=item['id'], kind='判断' if judgment else item['kind'],
                decision='accept' if allow else 'blocked', evidence=evidence,
                warnings=len(item['review_notes' if judgment else 'warnings']),
                blockers=list(item['blockers']))


def _review_taxonomy(tax, store, docs, index, decisions):
    # Only definitions backed by approved judgments become proposals.
    # After each decision, re-evaluate names, endpoints and inheritance. A
    # relation can become eligible once both of its endpoints are approved.
    view = tax.state(store, docs)
    remaining = len(view['pending'])
    while True:
        available = (x for x in view['pending'] if x['can_accept'] and not x['blockers'])
        item = next(available, None)
        if item is None:
            break
        record = _audit(item, 'taxonomy', index)
        result = tax.decide(store, docs, item['id'], 'accept', checked=True)
        _require(result == 'accepted', '本体审批未保存')
        decisions.append(record)
        view = tax.state(store, docs)
        _require(len(view['pending']) < remaining, '本体审批没有推进')
        remaining = len(view['pending'])
    decisions.extend(_audit(x, 'taxonomy', index) for x in view['pending'])
    return view


def publish(path: Path, report: dict, docs: dict) -> dict:
    """Return reopened visible rows, approved ontology context and an audit.

    Use a fresh per-question temporary folder. Reusing an approval directory
    fails closed so that another question's evidence cannot become visible.
    """
    stats = dict(pending=0, approved=0, blocked=0, visible=0, taxonomy_approved=0,
                 taxonomy_blocked=0, classes=0, relations=0, evidence=0,
                 revocation_checked=False, revoked_ok=False, restored_ok=False, error='')
    decisions = []
    result = dict(rows=[], taxonomy=dict(classes=[], relations=[]), stats=stats,
                  decisions=decisions)
    stage = 'isolation'
    try:
        root = Path(path) / 'approval'
        root.mkdir(parents=True, exist_ok=False)
        memory_path, taxonomy_path = root / 'memory.sqlite3', root / 'taxonomy.sqlite3'
        store = MemoryStore(memory_path)
        tax = Taxonomy(taxonomy_path)
        stage = 'draft'
        batch = store.save_draft(report, docs)
        pending = store.pending(docs)
        stats['pending'] = len(pending)
        _require(pending and len(pending) == report['简报']['结论数']
                 and all(r['batch_id'] == batch for r in pending), '草稿和待审队列不一致')
        _require(not store.visible(docs) and not tax.state(store, docs)['pending'],
                 '未批先用')
        index = {(k, doc.provenance['版本'], p['位置']):p['原话']
                 for k, doc in docs.items() for p in doc.current}
        stage = 'judgment'
        approved = set()
        for item in pending:
            audit = _audit(item, 'judgment', index)
            if audit['decision'] == 'accept':
                outcome = store.decide(item['id'], 'accept', docs, checked=True)
                _require(outcome == 'accepted', '判断审批未保存')
                approved.add(item['id'])
                stats['approved'] += 1
                stats['evidence'] += len(audit['evidence'])
            else:
                stats['blocked'] += 1
            decisions.append(audit)
        rows = store.visible(docs)
        _require(approved == {r['id'] for r in rows}, '缺少核准记录或出现未批准记录')
        stage = 'taxonomy'
        state = _review_taxonomy(tax, store, docs, index, decisions)
        stats.update(taxonomy_approved=len(state['active']), taxonomy_blocked=len(state['pending']),
                     classes=len(state['classes']), relations=len(state['relations']))
        stage = 'reopen'
        store, tax = MemoryStore(memory_path), Taxonomy(taxonomy_path)
        context = tax.context(store, docs)
        _require(rows == store.visible(docs)
                 and context == dict(classes=state['classes'], relations=state['relations']),
                 '重开后记录或定义不一致')
        stage = 'revoke'
        # Removing authority must hide both evidence and derived definitions.
        hidden = tax.state(store, {})
        stats['revocation_checked'] = bool(approved)
        _require(not store.visible({}) and not store.pending({}) and not store.existing({})
                 and not any(hidden[k] for k in ('pending', 'active', 'paused', 'classes', 'relations'))
                 and tax.context(store, {}) == dict(classes=[], relations=[]),
                 '撤销原件授权后仍有可查记录')
        stats['revoked_ok'] = bool(approved)
        stage = 'restore'
        restored = store.visible(docs)
        definitions = tax.context(store, docs)
        _require(rows == restored and definitions == context, '恢复授权后结果不一致')
        # Reopening the reviewed snapshot checks persistence and source rights.
        # A separate journal can still suspend a judgment or one of its sources.
        # Reuse only its current view, including dependent ontology definitions.
        stage = 'reuse'
        active = RevisionStore(root / 'revision.sqlite3').filter_rows(restored)
        allowed = {row['id'] for row in active}
        definitions = tax.context(ActiveDefinitions(store, allowed), docs)
        stats.update(visible=len(active), restored_ok=bool(approved),
                     classes=len(definitions['classes']), relations=len(definitions['relations']))
        result.update(rows=active, taxonomy=definitions)
        if not approved:
            stats['error'] = 'judgment: 没有可核准的判断'
    except (ValueError, TypeError, KeyError, OSError, sqlite3.Error,
            AttributeError, IndexError, RecursionError, OverflowError) as exc:
        # Do not include the contents of model replies, SQLite paths or
        # disallowed evidence in exceptions returned to downstream components.
        detail = str(exc)[:150] if type(exc) is ValueError else ''
        stats['error'] = f'{stage}: {type(exc).__name__} {detail}'.strip()
    return result
