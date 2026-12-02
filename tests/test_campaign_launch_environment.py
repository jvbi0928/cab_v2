import pytest
from tools.launch_fifty_scene_campaign import proxy_arguments


def test_forward_only_explicit_proxy_variables_not_credentials():
    args=proxy_arguments(dict(https_proxy='http://127.0.0.1:7890',OPENAI_API_KEY='must-not-copy',HOME='/private'))
    assert args==['--setenv=HTTPS_PROXY=http://127.0.0.1:7890','--setenv=https_proxy=http://127.0.0.1:7890']


@pytest.mark.parametrize('environment',[
    dict(HTTPS_PROXY='http://a',https_proxy='http://b'),
    dict(HTTP_PROXY='http://user:secret@example.test'),dict(HTTP_PROXY='file:///private'),
    dict(NO_PROXY='localhost\nOPENAI_API_KEY=secret')])
def test_reject_ambiguous_secret_or_malformed_proxy(environment):
    with pytest.raises(ValueError):proxy_arguments(environment)
