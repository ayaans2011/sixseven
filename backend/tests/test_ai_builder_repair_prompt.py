from routes.ai_builder import _build_autonomous_repair_prompt, _clean_build_error


def test_clean_build_error_removes_ansi_terminal_codes():
    raw = "\x1b[31mBuild failed\x1b[0m: cannot reassign to const"
    cleaned = _clean_build_error(raw)
    assert cleaned == "Build failed: cannot reassign to const"
    assert "\x1b" not in cleaned


def test_autonomous_repair_prompt_targets_const_context_state_reassignment():
    files = {
        "src/pages.js": (
            "export function DashboardPage(){"
            "const { orders } = useContext(StoreContext);"
            "orders = data;"
            "}"
        ),
        "src/context.js": "export const StoreContext = createContext(null);",
    }
    prompt = _build_autonomous_repair_prompt(
        "Build a dashboard",
        "src/pages.js: cannot reassign to a variable declared with const",
        files,
    )
    assert "cannot reassign to a variable declared with const" in prompt
    assert "inspect the StoreContext provider" in prompt
    assert "use its actual setter" in prompt
    assert "Do not invent setter names" in prompt
    assert "src/pages.js" in prompt
    assert "cannot reassign to a variable declared with const" in prompt


def test_autonomous_repair_prompt_uses_let_only_for_local_mutable_values():
    prompt = _build_autonomous_repair_prompt(
        "Build a page",
        "Cannot assign to constant variable",
        {"src/page.js": "const total = 0; total = 1;"},
    )
    assert "change only that declaration to let" in prompt
    assert "do not merely suppress the error" in prompt
