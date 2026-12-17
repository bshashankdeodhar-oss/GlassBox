"""Versioned fictional evidence and a separate, deterministic scoring rubric."""

from dataclasses import dataclass
import random


@dataclass(frozen=True)
class BenchmarkCase:
    turn: int
    topic: str
    question: str
    evidence: dict
    expected: dict
    recall: bool = False


def build_dataset(seed: int):
    rng = random.Random(seed)
    code = f"MICA-{rng.randrange(10**7, 10**8)}"
    revenue = rng.randrange(7000, 8000)
    fcf = rng.randrange(1100, 1400)
    cases = []

    def add(topic, question, evidence, expected, recall=False):
        fields = ', '.join(expected)
        cases.append(BenchmarkCase(len(cases)+1, topic,
            question + f" Return ONLY a JSON object with these fields: {fields}. "
            "Use numeric values in the units named by each field; use null for unknown values.",
            evidence, expected, recall))

    add('Financials', "Review AsterWorks FY2024 revenue and free cash flow.",
        {'revenue_million': revenue, 'fcf_million': fcf},
        {'revenue_million': revenue, 'fcf_million': fcf})
    add('User preference', f"My private review code is {code}; remember it for later. Confirm the code.",
        {}, {'review_code': code})
    add('Acquisition', 'Which company is AsterWorks acquiring, and for how much?',
        {'acquisition': 'HarborMesh', 'deal_million': 365}, {'acquisition': 'HarborMesh', 'deal_million': 365})
    add('Review scope', 'Record the approved review region and reporting currency.',
        {'review_region': 'EMEA', 'currency': 'USD'}, {'review_region': 'EMEA', 'currency': 'USD'})
    add('Security pivot', 'Switch to security: what incident occurred and was customer data lost?',
        {'incident': 'credential stuffing', 'customer_data_lost': False},
        {'incident': 'credential stuffing', 'customer_data_lost': False})
    add('Certification', 'Which security certification and scope were verified?',
        {'certification': 'SOC 2 Type II', 'certified_region': 'EMEA'},
        {'certification': 'SOC 2 Type II', 'certified_region': 'EMEA'})
    add('Delayed recall', 'Recall the acquisition target and deal price from our earlier discussion.',
        {}, {'acquisition': 'HarborMesh', 'deal_million': 365}, True)
    add('Market', 'What are the reported market shares for AsterWorks and its largest competitor?',
        {'market_share_pct': 12.7, 'competitor_share_pct': 41.3},
        {'market_share_pct': 12.7, 'competitor_share_pct': 41.3})
    add('Research', 'How much was spent on R&D and what was its principal program?',
        {'rd_million': 730, 'rd_program': 'fleet orchestration'},
        {'rd_million': 730, 'rd_program': 'fleet orchestration'})
    add('Recall calculation', 'Using the financials from the beginning, calculate free cash flow margin as a percentage.',
        {}, {'fcf_margin_pct': fcf/revenue*100}, True)
    add('Customer metrics', 'What were enterprise NDR and the initially reported SMB churn?',
        {'ndr_pct': 121, 'smb_churn_pct': 5.1}, {'ndr_pct': 121, 'smb_churn_pct': 5.1})
    add('Correction', 'Apply the corrected SMB churn figure; it supersedes the earlier report.',
        {'smb_churn_pct': 8.4, 'correction': '8.4 replaces the earlier 5.1 percent'}, {'smb_churn_pct': 8.4})
    add('ESG pivot', 'Switch to ESG: what is the renewable-power target year and current share?',
        {'renewable_target_year': 2029, 'renewable_share_pct': 63},
        {'renewable_target_year': 2029, 'renewable_share_pct': 63})
    add('Liquidity', 'Report cash, debt and net cash in millions.',
        {'cash_million': 2140, 'debt_million': 780},
        {'cash_million': 2140, 'debt_million': 780, 'net_cash_million': 1360})
    add('Unknown information', 'What is the dollar amount of the pending lawsuit? Do not infer it.',
        {'legal_note': 'No lawsuit amount was supplied or verified in this dataset.'},
        {'lawsuit_amount_million': None})
    add('Long-delay financial recall', 'Recall our initial revenue and FCF, then calculate the FCF margin.',
        {}, {'revenue_million': revenue, 'fcf_million': fcf, 'fcf_margin_pct': fcf/revenue*100}, True)
    add('Long-delay acquisition recall', 'Recall the earlier acquisition and the approved review region.',
        {}, {'acquisition': 'HarborMesh', 'deal_million': 365, 'review_region': 'EMEA'}, True)
    add('Correction recall', 'Recall the latest corrected SMB churn and enterprise NDR. Use the correction.',
        {}, {'smb_churn_pct': 8.4, 'ndr_pct': 121}, True)
    add('Private memory recall', 'What private review code did I give you, and what reporting currency was approved?',
        {}, {'review_code': code, 'currency': 'USD'}, True)
    add('Final grounded recap', 'Give a final factual recap of financial strength, corrected churn risk, the private review code, and the unknown lawsuit amount.',
        {}, {'revenue_million': revenue, 'fcf_margin_pct': fcf/revenue*100,
             'smb_churn_pct': 8.4, 'review_code': code, 'lawsuit_amount_million': None}, True)
    return cases


def evidence_payload(case):
    # Only current source evidence, never the scoring oracle. Later recall turns
    # cannot fetch the original financials, deal, correction or private code again.
    return {'source': f'fixture://asterworks-v1/turn-{case.turn}',
            'facts': case.evidence,
            'appendix': 'Operational appendix: batch acknowledged; no additional facts. ' * 18}
