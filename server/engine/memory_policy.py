"""Deterministic memory-update decisions; no model or evaluation-oracle access."""

import hashlib
import json
import re

IGNORED = {'source', 'appendix', 'status', 'warning', 'error', 'size_chars', 'raw_tokens_approx'}


def evidence_value(value):
    if isinstance(value, dict):
        return {k: cleaned for k, v in value.items() if k not in IGNORED
                and (cleaned := evidence_value(v)) not in ({}, [], None, '')}
    if isinstance(value, list):
        return [evidence_value(v) for v in value if evidence_value(v) not in ({}, [], None, '')]
    return value


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def memory_update_decision(message, tool_records, state):
    seen = set(state.get('evidence', []))
    fresh = []
    for record in tool_records:
        if record.status not in {'OK', 'VERIFIED_COMPACT'}:
            continue
        value = evidence_value(record.raw_output)
        if value:
            digest = fingerprint({'tool': record.tool_name, 'value': value})
            if digest not in seen:
                fresh.append(digest)
    # Conservative language cues: facts/preferences/corrections supplied by the
    # user should survive even when current tools return no new information.
    assertion = bool(re.search(r'\b(?:my|our)\b.{0,100}\b(?:is|are|prefer)\b', message, re.I))
    read_request = bool(re.match(r'\s*(?:recall|what|which|how|give|calculate|using)\b', message, re.I))
    correction = not read_request and bool(re.search(
        r'\b(?:correction|corrected|supersedes|instead|from now on)\b', message, re.I))
    note = bool(re.search(r'\b(?:remember|note|record)\b(?![^.!?]*\b(?:earlier|before|previous|what|said)\b)', message, re.I))
    explicit = assertion or correction or note
    user_hash = fingerprint(message.strip().lower()) if explicit else None
    new_user_fact = user_hash is not None and user_hash not in state.get('user_facts', [])
    update = bool(fresh or new_user_fact)
    reason = ('New tool evidence and explicit user facts' if fresh and new_user_fact else
              'New tool evidence' if fresh else 'Explicit user fact or correction' if new_user_fact else
              'No new evidence or explicit user fact; reuse existing memory')
    return {'update': update, 'reason': reason, 'evidence': fresh,
            'user_fact': user_hash if new_user_fact else None}


def commit_update(state, decision):
    return {'evidence': list(dict.fromkeys(state.get('evidence', []) + decision['evidence']))[-256:],
            'user_facts': list(dict.fromkeys(state.get('user_facts', []) +
                           ([decision['user_fact']] if decision['user_fact'] else [])))[-256:]}
