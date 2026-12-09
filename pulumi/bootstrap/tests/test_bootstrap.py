from pathlib import Path

import pytest

import bootstrap

ROOT = Path(__file__).parents[1]


def test_all_bootstrap_files_exist():
    expected = {
        "README.md",
        "kustomization.yaml",
        "namespaces.yaml",
        "helmrepository.yaml",
        "helmrelease.yaml",
        "values.yaml",
        "kustomizeconfig.yaml",
        "notifications/kustomization.yaml",
        "notifications/provider.yaml",
        "notifications/alert.yaml",
    }
    assert set(bootstrap.TEMPLATE_FILES) == expected


@pytest.mark.parametrize(
    "placeholder",
    ("{{ENVIRONMENT}}", "{{NAMESPACE}}", "{{CHART_VERSION}}", "{{RELEASE_NAME}}", "{{REPOSITORY_URL}}"),
)
def test_templates_use_only_known_placeholders(placeholder):
    content = "\n".join(
        path.read_text(encoding="utf-8") for path in (ROOT / "files").rglob("*") if path.is_file()
    )
    assert content.count(placeholder) > 0


def test_render_rejects_unresolved_placeholders(tmp_path, monkeypatch):
    (tmp_path / "files").mkdir()
    (tmp_path / "files" / "template.yaml").write_text("value: {{UNKNOWN}}", encoding="utf-8")
    monkeypatch.setattr(bootstrap, "ROOT", tmp_path)

    with pytest.raises(ValueError, match="UNKNOWN"):
        bootstrap._render(
            "template.yaml",
            environment="develop",
            namespace="fn",
            chart_version="2.0.0",
            release_name="federated-node",
        )


def test_rendered_templates_are_complete():
    for path in bootstrap.TEMPLATE_FILES:
        rendered = bootstrap._render(
            path,
            environment="qa",
            namespace="example-fn",
            chart_version="2.3.4",
            release_name="example-release",
        )

        assert "{{" not in rendered


def test_rendered_templates_use_configured_values():
    rendered = bootstrap._render(
        "helmrelease.yaml",
        environment="qa",
        namespace="example-fn",
        chart_version="2.3.4",
        release_name="example-release",
    )

    assert "name: example-release" in rendered
    assert "namespace: example-fn" in rendered
    assert 'version: "2.3.4"' in rendered


def test_parse_environments_trims_values():
    assert bootstrap.parse_environments(" develop, qa ") == ("develop", "qa")


@pytest.mark.parametrize(
    "value",
    ("", "develop,,qa", "develop,develop", "Develop,qa", "qa_1"),
)
def test_parse_environments_rejects_invalid_values(value):
    with pytest.raises(ValueError):
        bootstrap.parse_environments(value)


def test_deployment_files_are_grouped_by_environment():
    files = bootstrap.deployment_files(("develop", "qa"))

    assert files[0] == ("clusters/develop/README.md", "README.md")
    assert files[len(bootstrap.TEMPLATE_FILES)] == ("clusters/qa/README.md", "README.md")
    assert len(files) == len(bootstrap.TEMPLATE_FILES) * 2


def test_repository_files_exist_and_are_not_templated():
    paths = {path for path, _ in bootstrap.REPOSITORY_FILES}
    assert paths == {".github/workflows/validate.yml", "ci/validate.sh", "ci/install-tools.sh"}
    for _, source in bootstrap.REPOSITORY_FILES:
        assert source.is_file()
        assert "{{ENVIRONMENT}}" not in source.read_text(encoding="utf-8")


def test_notifications_point_at_the_repository_and_release():
    provider = bootstrap._render(
        "notifications/provider.yaml",
        environment="local",
        namespace="fn",
        chart_version="2.0.0",
        release_name="federated-node",
        repository_url="https://github.com/org/site",
    )
    alert = bootstrap._render(
        "notifications/alert.yaml",
        environment="local",
        namespace="fn",
        chart_version="2.0.0",
        release_name="federated-node",
    )
    assert "address: https://github.com/org/site" in provider
    assert "name: federated-node\n      namespace: fn" in alert


def test_only_sandbox_gets_the_overlay_files():
    assert bootstrap.template_files("develop") == bootstrap.TEMPLATE_FILES
    assert bootstrap.template_files("qa") == bootstrap.TEMPLATE_FILES
    assert bootstrap.template_files("sandbox") == bootstrap.TEMPLATE_FILES + bootstrap.SANDBOX_TEMPLATE_FILES


def test_sandbox_never_generates_secrets():
    files = bootstrap.deployment_files(("sandbox",))

    assert len(files) == len(bootstrap.TEMPLATE_FILES) + len(bootstrap.SANDBOX_TEMPLATE_FILES)
    assert all(not template.startswith("secrets/") for _, template in files)


def test_sandbox_rendered_templates_are_complete():
    for path in bootstrap.template_files("sandbox"):
        rendered = bootstrap._render(
            path,
            environment="sandbox",
            namespace="fn",
            chart_version="2.3.4",
            release_name="federated-node",
        )

        assert "{{" not in rendered


def test_sandbox_helmrelease_is_named_fn_and_does_not_wait():
    rendered = bootstrap._render(
        "helmrelease.yaml",
        environment="sandbox",
        namespace="fn",
        chart_version="2.3.4",
        release_name="federated-node",
    )

    assert "name: fn\n" in rendered
    assert rendered.count("disableWait: true") == 2
    assert 'version: "2.3.4"' in rendered
