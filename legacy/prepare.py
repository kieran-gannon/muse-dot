"""Stage the integration in an ignored copy. Leave the original harness intact."""
from pathlib import Path
import shutil
import sys

base = Path(__file__).resolve().parent
src = Path(sys.argv[1]).resolve()
dst = base / "local/harness"
dst.mkdir(parents=True, exist_ok=True)
for name in ("Cargo.toml", "Cargo.lock"):
    shutil.copy(src / name, dst / name)
for name in ("src", "tests"):
    shutil.copytree(src / name, dst / name, dirs_exist_ok=True)
shutil.copy(base / "muse.rs", dst / "src/muse.rs")
with (dst / "src/lib.rs").open("a") as lib:
    lib.write("\nmod muse;\n")
engine = dst / "src/engine.rs"
code = engine.read_text()
anchor = "if let Some(question) = clarification_question(&authorization) {"
route = """if let Some(prompt) = crate::muse::question(&heard) {
                let answer = crate::muse::ask(&t.c.state_dir, prompt).await
                    .unwrap_or_else(|_| "I couldn't get a complete reply from Muse.".to_owned());
                (answer, "muse", false, false)
            } else """
if code.count(anchor) != 1:
    raise RuntimeError("Unexpected RootDot engine revision")
code = code.replace(anchor, route + anchor)
# Keep Muse turns out of the default model's conversation history.
code = code.replace('"continue_conversation":asks_question(', '"continue_conversation":route != "muse" && asks_question(')
start = code.index("        self.history.lock().await.remember(")
end = code.index("        emit(tx,json!", start)
engine.write_text(code[:start] + '        if route != "muse" {\n' + code[start:end]
                  + '        }\n' + code[end:])
