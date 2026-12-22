"""C++ candidates: crapper's reader, Unreal noise macros, boilerplate and test files."""

from pathlib import Path

import pytest

from dryer import cpp, scan
from dryer.cli import run, select_files, parse_args
from dryer.scan import find_duplicates, scan_files


def _write(root: Path, relative: str, text: str = "") -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _module(root: Path) -> Path:
    """An Unreal project with one module, so files get the Unreal rules."""

    _write(root, "Game.uproject", "{}")
    _write(root, "Source/Game/Game.Build.cs")
    return root / "Source" / "Game"


def _pairs(root: Path, files: list[Path], threshold: float = 0.0):
    entries, warnings = scan_files(files, root, min_lines=1, min_nodes=1)
    assert warnings == []
    return entries, find_duplicates(entries, threshold)


def _score(root: Path, left: str, right: str, unreal: bool = True) -> float:
    base = _module(root) if unreal else root
    files = [_write(base, "Left.cpp", left), _write(base, "Right.cpp", right)]
    entries, found = _pairs(root, files)
    assert len(entries) == 2
    return found[0].score if found else 0.0


TICK_LEFT = """\
void AFoo::Tick(float DeltaSeconds)
{
    SCOPE_CYCLE_COUNTER(STAT_FooTick);
    UE_LOG(LogFoo, Verbose, TEXT("tick %f"), DeltaSeconds);
    check(Target != nullptr);
    const FVector Delta = Target->GetActorLocation() - GetActorLocation();
    if (Delta.Size() > Range)
    {
        SetActorLocation(GetActorLocation() + Delta.GetSafeNormal() * Speed * DeltaSeconds);
    }
}
"""

TICK_RIGHT = """\
void ABar::Tick(float Dt)
{
    TRACE_CPUPROFILER_EVENT_SCOPE(ABar::Tick);
    const FVector Offset = Goal->GetActorLocation() - GetActorLocation();
    if (Offset.Size() > Radius)
    {
        UE_CLOG(bVerbose, LogBar, Log, TEXT("moving"))
        SetActorLocation(GetActorLocation() + Offset.GetSafeNormal() * Velocity * Dt);
    }
}
"""


def test_functions_that_differ_only_in_log_assert_and_profiling_lines_and_locals_match(tmp_path):
    assert _score(tmp_path, TICK_LEFT, TICK_RIGHT) >= 0.9


def test_the_same_macros_are_ordinary_calls_outside_unreal_code(tmp_path):
    # Outside Unreal a statement macro needs its `;` to parse.
    right = TICK_RIGHT.replace('TEXT("moving"))', 'TEXT("moving"));')
    assert _score(tmp_path, TICK_LEFT, right, unreal=False) < 0.9


def test_a_noise_macro_inside_an_expression_stays_as_a_marker(tmp_path):
    guarded = "void A::F(int X)\n{\n    if (!ensure(Ptr)) { return; }\n    Use(X);\n}\n"
    plain = "void A::G(int Y)\n{\n    if (!Ptr) { return; }\n    Use(Y);\n}\n"
    assert _score(tmp_path, guarded, plain) < 1.0


def test_loctext_is_a_literal_like_any_string(tmp_path):
    left = 'void A::F()\n{\n    Label->SetText(LOCTEXT("Key", "Hello"));\n}\n'
    right = 'void A::G()\n{\n    Label->SetText(NSLOCTEXT("Ns", "Other", "World"));\n}\n'
    assert _score(tmp_path, left, right) == 1.0


def test_template_callees_keep_their_name_and_compare_type_arguments_by_shape(tmp_path):
    cast = "void A::F()\n{\n    auto* P = Cast<APawn>(Owner);\n    P->Spawn<AActor>(Cls);\n}\n"
    other = "void A::G()\n{\n    auto* C = Cast<ACharacter>(Thing);\n    C->Spawn<AItem>(Kind);\n}\n"
    checked = "void A::H()\n{\n    auto* C = CastChecked<ACharacter>(Thing);\n    C->Make<AItem>(Kind);\n}\n"
    assert _score(tmp_path / "same", cast, other) == 1.0
    assert _score(tmp_path / "different", cast, checked) < 1.0


def test_a_qualified_callee_keeps_its_last_name(tmp_path):
    left = "int A::F(int X)\n{\n    return FMath::Max(X, 0) + Super::F(X);\n}\n"
    right = "int B::G(int Y)\n{\n    return Math::Max(Y, 1) + Base::F(Y);\n}\n"
    other = "int B::G(int Y)\n{\n    return FMath::Min(Y, 1) + Super::F(Y);\n}\n"
    assert _score(tmp_path / "same", left, right) == 1.0
    assert _score(tmp_path / "different", left, other) < 1.0


REPLICATED = """\
void {cls}::GetLifetimeReplicatedProps(TArray<FLifetimeProperty>& Out) const
{{
    Super::GetLifetimeReplicatedProps(Out);
    DOREPLIFETIME({cls}, Health);
    DOREPLIFETIME({cls}, Ammo);
    DOREPLIFETIME_CONDITION({cls}, Armor, COND_OwnerOnly);
}}
"""


def test_boilerplate_overrides_are_not_compared(tmp_path):
    module = _module(tmp_path)
    files = [
        _write(module, "A.cpp", REPLICATED.format(cls="AFoo")),
        _write(module, "B.cpp", REPLICATED.format(cls="ABar")),
    ]
    entries, _ = _pairs(tmp_path, files)
    assert entries == []


def test_a_project_adds_names_to_the_ignore_list(tmp_path):
    module = _module(tmp_path)
    _write(tmp_path, ".ubmode/unreal.toml", '[dryer]\nignore_functions = ["Tick"]\n')
    files = [_write(module, "A.cpp", TICK_LEFT), _write(module, "B.cpp", TICK_RIGHT)]
    entries, _ = _pairs(tmp_path, files)
    assert entries == []


def test_a_dryer_ignore_comment_skips_the_function_below_it(tmp_path):
    module = _module(tmp_path)
    marked = "// Mirrors ABar on purpose.\n// dryer:ignore\ntemplate <typename T>\n" + TICK_LEFT
    later = TICK_RIGHT + "\n// dryer:ignore\n\nint Away() { return 1; }\n"
    files = [_write(module, "A.cpp", marked), _write(module, "B.cpp", later)]
    entries, _ = _pairs(tmp_path, files)
    # The marked template is skipped; a blank line breaks the mark's link to Away.
    assert sorted((Path(e.file).name, e.start_line) for e in entries) == [("B.cpp", 1), ("B.cpp", 14)]


def test_generated_files_and_test_files_are_not_walked_unless_tests_are_asked_for(tmp_path):
    module = _module(tmp_path)
    _write(module, "Foo.cpp", TICK_LEFT)
    _write(module, "Foo.gen.cpp", TICK_LEFT)
    _write(module, "Foo.generated.h", TICK_LEFT)
    _write(module, "Foo.spec.cpp", TICK_RIGHT)
    _write(module, "Test/Helpers.cpp", TICK_RIGHT)
    _write(module, "Tests/More.cpp", TICK_RIGHT)
    _write(tmp_path, "Intermediate/Build/Win64/Foo.cpp", TICK_LEFT)

    def names(argv):
        return sorted(p.relative_to(module).as_posix() for p in select_files(parse_args(argv)))

    assert names(["--root", str(tmp_path)]) == ["Foo.cpp"]
    assert names(["--root", str(tmp_path), "--include-tests"]) == [
        "Foo.cpp",
        "Foo.spec.cpp",
        "Test/Helpers.cpp",
        "Tests/More.cpp",
    ]


def test_a_function_that_does_not_parse_is_reported(tmp_path):
    module = _module(tmp_path)
    broken = "void A::F()\n{\n    Owner->*Member(1, 2);\n    int = ;\n}\n"
    entries, warnings = scan_files([_write(module, "A.cpp", broken)], tmp_path, 1, 1)
    assert len(warnings) == 1
    assert warnings[0].startswith("Source/Game/A.cpp: C++ parse error inside F (line")
    assert "[macros] in .ubmode/unreal.toml" in warnings[0]


def test_a_bad_config_stops_the_run_before_any_report(tmp_path, capsys):
    _write(_module(tmp_path), "A.cpp", TICK_LEFT)
    _write(tmp_path, ".ubmode/unreal.toml", "[dryer]\nignore = []\n")
    assert run(["--root", str(tmp_path)]) == 1
    assert "unknown [dryer] key ignore" in capsys.readouterr().err
    assert not (tmp_path / ".metrics").exists()


def test_without_crapper_cpp_files_are_skipped_with_one_warning(tmp_path, monkeypatch):
    def missing(source, path):
        raise ImportError("crapper is not installed")

    monkeypatch.setattr(cpp, "definitions", missing)
    module = _module(tmp_path)
    files = [_write(module, "A.cpp", TICK_LEFT), _write(module, "B.cpp", TICK_RIGHT)]
    entries, warnings = scan.scan_files(files, tmp_path, 1, 1)
    assert entries == []
    assert warnings == [
        "skipped 2 C++ file(s): C++ needs crapper, installed or checked out next to dryer "
        "as crapper or unreal-crapper"
    ]


@pytest.mark.parametrize("name", ["check", "checkf", "verify", "ensureMsgf", "UE_LOG", "UE_VLOG_UELOG"])
def test_noise_families_cover_the_engine_spellings(name):
    assert cpp.noise_family(name) is not None


@pytest.mark.parametrize("name", ["checkout", "Check", "ensured", "LOG"])
def test_ordinary_names_are_not_noise(name):
    assert cpp.noise_family(name) is None
