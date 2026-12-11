"""Exercise workspace tabs and appearance without contacting the configured upstream."""
import json
import os
import shutil
from html.parser import HTMLParser
from pathlib import Path

import pytest

from config import AppConfig
from routers import dashboard, webchat


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.links.append(dict(attrs))


def test_both_usage_entries_are_native_new_tab_links():
    parser = Links()
    parser.feed(webchat.render_chat_html("test", AppConfig()))
    entries = [link for link in parser.links if link.get("id") in {"usage", "quota"}]
    assert {link["id"] for link in entries} == {"usage", "quota"}
    for entry in entries:
        assert (entry["href"], entry["target"], entry["rel"]) == ("/usage", "_blank", "opener")
    for headers in [webchat._headers("test"), dashboard._response_headers("test")]:
        assert headers["Cross-Origin-Opener-Policy"] == "same-origin"


def test_theme_follows_system_until_overridden_and_synchronizes_across_tabs(workspace_pages):
    context, origin = workspace_pages
    chat, usage = context.new_page(), context.new_page()
    for page, path in [(chat, "/chat"), (usage, "/usage")]:
        page.emulate_media(color_scheme="dark")
        page.goto(origin + path)
        assert page.locator("#theme-mode").input_value() == "auto"
        assert page.locator("html").get_attribute("data-theme") == "dark"
        assert page.evaluate("localStorage.getItem('fanzha.theme')") is None
        page.emulate_media(color_scheme="light")
        page.locator('html[data-theme="light"]').wait_for(state="attached")

    chat.locator("#theme-mode").select_option("dark")
    usage.locator('html[data-theme="dark"]').wait_for(state="attached")
    assert usage.locator("#theme-mode").input_value() == "dark"
    usage.reload()
    assert usage.locator("#theme-mode").input_value() == "dark"
    usage.set_viewport_size({"width": 390, "height": 844})
    usage.locator("#usage-menu").click()
    usage.locator("#lang-btn").click()
    assert usage.get_by_label("Appearance theme").locator("option").all_text_contents() == ["System", "Light", "Dark"]
    usage.get_by_label("Appearance theme").select_option("light")
    chat.locator('html[data-theme="light"]').wait_for(state="attached")
    chat.emulate_media(color_scheme="dark")
    assert chat.locator("#theme-mode").input_value() == "light"
    assert chat.locator("html").get_attribute("data-theme") == "light"
    chat.reload()
    assert chat.locator("#theme-mode").input_value() == "light"
    chat.locator("#theme-mode").select_option("auto")
    usage.locator('#theme-mode option[value="auto"]:checked').wait_for(state="attached")
    assert chat.locator("html").get_attribute("data-theme") == "dark"
    assert usage.locator("html").get_attribute("data-theme") == "light"
    usage.emulate_media(color_scheme="dark")
    usage.locator('html[data-theme="dark"]').wait_for(state="attached")


@pytest.fixture
def workspace_pages():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as runner:
        candidates = [shutil.which("google-chrome"), shutil.which("chromium"), runner.chromium.executable_path]
        for relative in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"):
            for variable in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
                if folder := os.environ.get(variable):
                    candidates.append(Path(folder) / relative)
        executable = next((str(path) for path in candidates if path and Path(path).is_file()), None)
        if not executable:
            pytest.skip("A local Chromium browser is required for the tab regression")
        browser = runner.chromium.launch(executable_path=executable, headless=True)
        context = browser.new_context(locale="zh-CN")
        origin = "http://127.0.0.1:8088"
        quota = {"code": 200, "data": {"used": 1, "remaining": 4, "limit": 5}}
        chat_html = webchat.render_chat_html("test", AppConfig())
        usage_html = dashboard.render_dashboard_html(quota, "", nonce="test")

        def respond(route):
            if route.request.is_navigation_request():
                usage = route.request.url == origin + "/usage"
                route.fulfill(content_type="text/html; charset=utf-8", body=usage_html if usage else chat_html,
                              headers=dashboard._response_headers("test") if usage else webchat._headers("test"))
            else:
                route.fulfill(content_type="application/json", body=json.dumps(quota))

        context.route("**/*", respond)
        yield context, origin
        browser.close()


def test_return_targets_exact_conversation_tab_and_falls_back_in_place(workspace_pages):
    context, origin = workspace_pages
    context.add_init_script("""
        const network = window.fetch.bind(window);
        window.fetch = (url, options) => {
          if (url !== "/chat/session/completions") return network(url, options);
          const encoder = new TextEncoder();
          const stream = new ReadableStream({start(controller) {
            window.finishReply = () => {
              const answer = {choices:[{delta:{content:"completed while usage was open"}}]};
              controller.enqueue(encoder.encode("data: " + JSON.stringify(answer) + "\\n\\ndata: [DONE]\\n\\n"));
              controller.close();
            };
          }});
          return Promise.resolve(new Response(stream, {headers:{"X-Conversation-Handle":"test-session", "X-Conversation-Scope":"test-account"}}));
        };
    """)
    first, second = context.new_page(), context.new_page()
    first.goto(origin + "/chat")
    second.goto(origin + "/chat")
    # Keep unsent work in both tabs, distinguishing a focus switch from a reload.
    first.locator("#input").fill("first draft")
    second.locator("#input").fill("second draft")
    for source, entry in [(first, "#usage"), (second, "#quota")]:
        with source.expect_popup() as popup:
            source.locator(entry).click()
        usage = popup.value
        usage.wait_for_load_state()
        assert usage.opener() == source
        usage.reload()
        assert usage.locator(".back-chat").inner_text() == "回到原对话"
        with usage.expect_event("close"):
            usage.locator(".back-chat").click()
        assert first.locator("#input").input_value() == "first draft"
        assert second.locator("#input").input_value() == "second draft"

    second.locator("#send").click()
    second.wait_for_function("typeof window.finishReply === 'function'")
    with second.expect_popup() as popup:
        second.locator("#quota").click()
    during_stream = popup.value
    second.evaluate("window.finishReply()")
    with during_stream.expect_event("close"):
        during_stream.locator(".back-chat").click()
    second.get_by_text("completed while usage was open", exact=True).wait_for()

    with first.expect_popup() as popup:
        first.locator("#quota").click()
    orphan = popup.value
    first.close()
    orphan.locator(".back-chat").click()
    assert orphan.url == origin + "/chat"
    direct = context.new_page()
    direct.set_viewport_size({"width": 390, "height": 844})
    direct.emulate_media(reduced_motion="reduce")
    direct.goto(origin + "/usage")
    assert direct.locator(".mobile-back-chat").get_attribute("title") == "打开对话"
    assert direct.locator("#overview").evaluate("el => getComputedStyle(el).animationName") == "none"
    direct.locator(".mobile-back-chat").click()
    assert direct.url == origin + "/chat"


def test_composer_model_and_voice_controls_fit_together(workspace_pages):
    context, origin = workspace_pages
    page = context.new_page()
    page.emulate_media(reduced_motion="reduce")
    page.goto(origin + "/chat")
    model = page.get_by_label("选择对话模型")
    for width in (320, 390, 800, 1440):
        page.set_viewport_size({"width": width, "height": 844})
        for choice in ("fanzha-ai", "fanzha-ai-en", "fanzha-ai-deep", "fanzha-ai-en-deep"):
            model.select_option(choice)
            assert model.evaluate("""select => {
                const box = element => element.getBoundingClientRect();
                const composer = box(select.closest(".composer"));
                const tools = box(select.parentElement);
                const controls = ["#voice-upload","#voice-record","#readSettings summary","#model","#send"]
                    .map(selector => box(document.querySelector(selector)));
                const picker = controls[3], send = controls[4];
                const css = getComputedStyle(select);
                const measure = document.createElement("canvas").getContext("2d");
                measure.font = css.fontWeight + " " + css.fontSize + " " + css.fontFamily;
                const labelWidth = measure.measureText(select.selectedOptions[0].text).width;
                return controls.every((rect, i) => rect.width > 0 && rect.left >= Math.max(0, composer.left) &&
                    rect.right <= Math.min(innerWidth, composer.right) && (!i || rect.left >= controls[i-1].right - 1)) &&
                    Math.abs(picker.top + picker.height / 2 - send.top - send.height / 2) < 2 &&
                    send.left - picker.right <= 8 && Math.abs(send.right - tools.right) < 2 &&
                    picker.width - parseFloat(css.paddingLeft) - parseFloat(css.paddingRight) >= labelWidth + 12;
            }"""), (width, choice)
            assert page.locator("#deepNote").is_visible() == choice.endswith("-deep")
        assert page.locator("#deepNote").evaluate("""note => {
            const composer = document.querySelector(".composer").getBoundingClientRect();
            const line = document.createRange();
            line.selectNodeContents(note);
            return [...line.getClientRects()].every(rect =>
                Math.abs((rect.left + rect.right) - (composer.left + composer.right)) < 3
            ) && note.getBoundingClientRect().top >= composer.bottom;
        }""")
        model.focus()
        model.press("Tab")
        assert page.locator("#send").evaluate("button => button === document.activeElement")
        page.locator("#readSettings summary").click()
        assert page.locator("#readMode").is_visible()
        popover = page.locator(".read-popover").bounding_box()
        assert 0 <= popover["x"] and popover["x"] + popover["width"] <= width
        page.locator("#readSettings summary").click()


def test_welcome_rotation_and_longest_title_on_small_screens(workspace_pages):
    context, origin = workspace_pages
    page = context.new_page()
    page.set_viewport_size({"width": 1440, "height": 844})
    page.emulate_media(reduced_motion="reduce")
    requests = []
    page.on("request", lambda request: requests.append(request.url))
    page.goto(origin + "/chat", wait_until="networkidle")
    new_chat = page.locator("#newChat")
    welcome = page.locator("#empty")

    def greeting():
        title, subtitle = welcome.evaluate("""node => [
            node.querySelector("h1").innerText.trim(), node.querySelector("p").innerText.trim()
        ]""")
        assert title and subtitle
        return title, subtitle

    initial_requests = requests.copy()
    first = [greeting()]
    for _ in range(30):
        new_chat.click()
        first.append(greeting())
    assert len(set(first)) == 31
    page.locator("#model").select_option("fanzha-ai-en-deep")
    assert greeting() == first[-1]

    longest = max(first, key=lambda pair: len(pair[0]))
    second = []
    for _ in range(31):
        new_chat.click()
        pair = greeting()
        second.append(pair)
        if pair == longest:
            for width in (320, 390, 1440):
                page.set_viewport_size({"width": width, "height": 844})
                assert welcome.evaluate("""node => {
                    const container = node.getBoundingClientRect();
                    const composerTop = document.querySelector(".composer").getBoundingClientRect().top;
                    return [...node.querySelectorAll("h1, p")].every(element => {
                        const range = document.createRange();
                        range.selectNodeContents(element);
                        return [...range.getClientRects()].every(rect =>
                            rect.left >= Math.max(0, container.left) - 1 &&
                            rect.right <= Math.min(innerWidth, container.right) + 1 && rect.bottom <= composerTop);
                    });
                }"""), width
    assert second[0] != first[-1]
    assert set(second) == set(first)
    assert requests == initial_requests
    page.reload()
    assert greeting() != second[-1]
