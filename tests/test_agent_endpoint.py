import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from api.chat import answer_question


def test_clarification_needs_no_network(monkeypatch):
    client = Mock(side_effect=AssertionError('must not call model'))
    monkeypatch.setattr('mas_platform.llm.client.make_llm_client', client)
    result = answer_question('分析一下')
    assert result['routing']['requires_clarification']
    assert result['clarification_for'] == '分析一下'
    assert result['run'] is None
    client.assert_not_called()


@pytest.mark.parametrize('question,pending,route', [
    ('铜价格', '', 'single_agent'),
    ('铜供需情况', '', 'fixed_workflow'),
    ('铜，库存未知', '采购建议', 'fixed_workflow'),
])
def test_endpoint_routes_and_preserves_evidence(monkeypatch, question, pending, route):
    settings = SimpleNamespace(llm=SimpleNamespace(api_key='test', provider='test', timeout_s=120, max_retries=3))
    monkeypatch.setattr('mas_platform.settings.load_settings', lambda: settings)
    feed = object()
    monkeypatch.setattr('mas_platform.reports.market_feed.load_market_feed', lambda **kwargs: feed)
    record = Mock()
    record.model_dump.return_value = {'evidence_id': 'test-evidence'}
    bundle = SimpleNamespace(records=[record])
    build = Mock(return_value=bundle)
    monkeypatch.setattr('mas_platform.decision.build_evidence_bundle', build)
    client = Mock()
    monkeypatch.setattr('mas_platform.llm.client.make_llm_client', lambda cfg: client)
    run = Mock()
    run.model_dump.return_value = {'snapshot_id': 'test-snapshot', 'success': True}
    single = Mock(return_value=run)
    workflow = Mock(return_value=run)
    monkeypatch.setattr('mas_platform.decision.analyze_market_question', single)
    monkeypatch.setattr('mas_platform.decision.run_market_workflow', workflow)
    monkeypatch.setattr('mas_platform.decision.single_agent.render_analysis_markdown', lambda *args: 'single')
    monkeypatch.setattr('mas_platform.decision.render_market_workflow_markdown', lambda *args: 'workflow')
    result = answer_question(question, pending)
    assert result['routing']['route'] == route
    assert result['evidence'] == [{'evidence_id': 'test-evidence'}]
    assert result['run']['snapshot_id'] == 'test-snapshot'
    assert result['clarification_for'] is None
    (workflow if route == 'fixed_workflow' else single).assert_called_once()
    (single if route == 'fixed_workflow' else workflow).assert_not_called()
    build.assert_called_once_with(feed)
    client.close.assert_called_once()
    assert settings.llm.timeout_s == 35
    assert settings.llm.max_retries == 1
