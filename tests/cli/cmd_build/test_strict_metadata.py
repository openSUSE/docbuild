"""Exercise metadata policy through the build CLI using local metadata files."""

import json
from unittest.mock import AsyncMock, Mock

from click.testing import CliRunner
from lxml import etree
import pytest

from docbuild import notifications
from docbuild.cli.cmd_build import cmd_run
from docbuild.cli.context import DocBuildContext
from docbuild.models.config.env import EnvConfig
from docbuild.tasks.build import runner as build
from docbuild.tasks.metadata import runner as metadata


async def fixture_metadata_worker(d, repo_dir, tmp_repo_dir, cache, **kw):
    if d.xml.is_prebuilt:
        from docbuild.tasks.metadata.daps import process_deliverable

        return await process_deliverable(d, repo_dir, tmp_repo_dir, cache, **kw)
    name = d.xml.dcfile.removeprefix("DC-")
    file = cache / d.paths.relpath / d.xml.dcfile
    file.parent.mkdir(parents=True, exist_ok=True)
    if name == "unsuccessful":
        return False, d
    if name == "fatal":
        raise PermissionError("metadata directory unavailable")
    if name == "stale":
        assert file.is_file()
        raise metadata.MetadataError("DAPS failure diagnostic")
    if name != "missing":
        docs = (
            []
            if name == "incomplete"
            else [
                {
                    "lang": "en-us",
                    "title": name,
                    "dcfile": d.xml.dcfile,
                    "format": {"html": "/guide/"},
                }
            ]
        )
        file.write_text(json.dumps({"docs": docs}))
    if name == "hit" and kw["on_skip"]:
        kw["on_skip"]()
    return True, d


def metadata_portal(tmp_path, work):
    """Build the requested mix of real portal entries and the CLI selector."""
    nodes = "".join(
        f'<deliverable xml:id="{name}"><dc file="DC-{name}"><format html="1"/></dc></deliverable>'
        for name in work
        if name not in {"old", "prebuilt", "named", "wildcard"}
    )
    selector = "sles/15/en-us"
    if "prebuilt" in work:
        nodes += """<deliverable type="prebuilt" xml:id="antora"><prebuilt>
        <title>Guide</title><url format="html" href="/guide.html"/>
        </prebuilt></deliverable>"""
        (tmp_path / "guide.html").write_text(
            '<script type="application/ld+json">{"inLanguage":"zz-zz"}</script>'
        )
    old_docset = ""
    if {"old", "named", "wildcard"}.intersection(work):
        selector = (
            "sles/*@unsupported/en-us"
            if len(work) == 1
            else "sles/*@supported,unsupported/en-us"
        )
        if "named" in work:
            selector = "sles/12/en-us"
        if "wildcard" in work:
            selector = "sles/*/en-us"
        old_docset = """<docset xml:id="sles.12" path="12" lifecycle="unsupported">
        <resources><locale lang="en-us"><branch>main</branch>
        <deliverable xml:id="legacy"><dc file="DC-old"><format html="1"/></dc></deliverable>
        </locale></resources></docset>"""
    xml = f"""<portal><product xml:id="sles"><name>SLES</name>
    <docset xml:id="sles.15" path="15" lifecycle="supported">
    <resources><locale lang="en-us"><branch>main</branch>{nodes}</locale></resources>
    </docset>{old_docset}</product></portal>"""
    tree = etree.ElementTree(etree.fromstring(xml))
    return tree, selector


@pytest.mark.parametrize(
    ("options", "work", "expected"),
    [
        ([], ["ok", "hit"], 0),
        (["--strict"], ["ok", "hit"], 0),
        ([], ["stale", "ok"], 0),
        (["--live"], ["missing", "ok", "incomplete"], 0),
        ([], ["missing", "incomplete"], 1),
        (["--strict"], ["ok", "stale"], 1),
        (["--strict", "--live"], ["incomplete", "ok"], 1),
        ([], ["fatal", "ok"], 1),
        ([], ["unsuccessful", "ok"], 0),
        ([], ["prebuilt", "ok"], 0),
        (["--strict"], ["prebuilt", "ok"], 1),
        ([], ["old"], 0),
        (["--strict"], ["old"], 0),
        ([], ["old", "stale"], 0),
        (["--strict"], ["old", "stale"], 1),
        ([], ["old", "ok"], 0),
        ([], ["named"], 0),
        ([], ["wildcard", "ok"], 0),
        (["sles/*/en-us"], ["named", "ok"], 0),
        (["sles/12/en-us"], ["wildcard", "named", "ok"], 0),
    ],
)
def test_metadata_policy(tmp_path, monkeypatch, options, work, expected):
    """A previous manifest and stale worker output cannot authorize compilation."""
    tree, selector = metadata_portal(tmp_path, work)
    for module in [metadata, build]:
        monkeypatch.setattr(module, "parse_portal_config", AsyncMock(return_value=tree))
    monkeypatch.setattr(cmd_run, "find_unmatched_doctypes", AsyncMock(return_value=[]))
    monkeypatch.setattr(cmd_run, "get_next_run_id", lambda **kw: (1, tmp_path))
    monkeypatch.setattr(metadata, "generate_homepage", lambda *args, **kw: None)
    monkeypatch.setattr(
        build, "resolve_actual_translations", AsyncMock(return_value={})
    )
    compile_docs = AsyncMock(return_value=[])
    monkeypatch.setattr(build, "process_with_shared_worktrees", compile_docs)
    sitemap = AsyncMock()
    monkeypatch.setattr(cmd_run, "generate_sitemap_with_progress", sitemap)
    manifest = tmp_path / "sles/15.json"
    old = tmp_path / "en-us/sles/15/DC-stale"
    old.parent.mkdir(parents=True)
    old.write_text(
        '{"docs":[{"title":"Previous","lang":"en-us","dcfile":"DC-stale","format":{"html":"/old/"}}]}'
    )
    manifest.parent.mkdir()
    manifest.write_text('{"old": true}')

    monkeypatch.setattr(metadata, "process_deliverable", fixture_metadata_worker)

    async def local_metadata(**kwargs):
        kwargs.update(
            tmp_metadata_dir=tmp_path,
            meta_cache_dir=tmp_path,
            json_cache_dir=tmp_path,
            prebuilt_dir=tmp_path,
        )
        return await metadata.process(**kwargs)

    monkeypatch.setattr(cmd_run, "metadata_process", local_metadata)
    notify = Mock()
    monkeypatch.setattr(notifications, "notify", notify)
    env = EnvConfig.from_dict(
        {
            "general": {"enable_mail": True},
            "mail": {
                "sender": "build@example.test",
                "smtp_host": "relay",
                "admin_emails": ["admin@example.test"],
            },
        }
    )
    result = CliRunner().invoke(
        cmd_run.run,
        ["-S", *options, selector],
        obj=DocBuildContext(envconfig=env),
    )
    assert result.exit_code == expected, (result.exception, result.output)
    state = json.loads((tmp_path / "run_state.json").read_text())
    assert notify.call_count == int(expected != 0)
    assert state["overall_outcome"] == ("failed" if expected else "success")
    if "fatal" in work:
        assert isinstance(result.exception, PermissionError)
    elif any(name not in {"ok", "hit", "old", "named", "wildcard"} for name in work):
        assert "Warning:" in result.output
        assert any(d["status"] == "failed" for d in state["deliverables"])
    if expected:
        compile_docs.assert_not_awaited()
        sitemap.assert_not_awaited()
        assert json.loads(manifest.read_text()) == {"old": True}
    else:
        names = {f"DC-{name}" for name in work if name in {"ok", "hit"}}
        compiled = {
            d.xml.dcfile for call in compile_docs.await_args_list for d in call.args[0]
        }
        assert compiled == (
            names | ({"DC-old"} if "old" in work or "named" in work else set())
        )
        if not names:
            sitemap.assert_awaited_once()
            return
        assert {
            d["docs"][0]["dcfile"]
            for d in json.loads(manifest.read_text())["documents"]
        } == names
        sitemap.assert_awaited_once()


@pytest.mark.parametrize("options", [[], ["--strict"], ["--strict", "-S"]])
def test_skip_metadata_bypasses_policy(tmp_path, monkeypatch, options):
    monkeypatch.setattr(cmd_run, "get_next_run_id", lambda **kw: (1, tmp_path))
    generate = AsyncMock()
    compile_docs = AsyncMock(return_value=0)
    monkeypatch.setattr(cmd_run, "metadata_process", generate)
    monkeypatch.setattr(cmd_run, "build_process", compile_docs)
    result = CliRunner().invoke(
        cmd_run.run,
        ["-M", "--no-sitemap", *options],
        obj=DocBuildContext(envconfig=EnvConfig.from_dict({})),
    )
    assert result.exit_code == 0
    generate.assert_not_awaited()
    assert compile_docs.await_args.kwargs["eligible"] is None
    assert compile_docs.await_args.kwargs["skip_repo_update"] == ("-S" in options)
