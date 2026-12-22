"""Reflected member blocks: two USTRUCTs with the same UPROPERTY bundle are one finding."""

from pathlib import Path

from dryer.cli import run
from dryer.extract import entries_in_source


def _write(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _module(root: Path) -> Path:
    _write(root, "Game.uproject", "{}")
    _write(root, "Source/Game/Game.Build.cs", "")
    return root / "Source" / "Game"


CONFIG_A = """\
USTRUCT(BlueprintType)
struct FWeaponConfig
{
    GENERATED_BODY()

    UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Weapon")
    float Damage = 0.f;

    UPROPERTY(EditAnywhere, BlueprintReadWrite, meta=(ClampMin="0.0", ClampMax="100.0"))
    int32 AmmoCount;

    UPROPERTY(EditAnywhere, BlueprintReadWrite)
    bool bReloadable;

    UPROPERTY(Replicated)
    TObjectPtr<AActor> Owner;
};

USTRUCT()
struct FToolConfig
{
    GENERATED_BODY()

    UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Tool")
    float Power = 1.f;

    UPROPERTY(EditAnywhere, BlueprintReadWrite, meta=(ClampMin="0.0", ClampMax="100.0"))
    int32 ChargeLevel;

    UPROPERTY(EditAnywhere, BlueprintReadWrite)
    bool bRechargeable;

    UPROPERTY(Replicated)
    TObjectPtr<AActor> Holder;
};

USTRUCT()
struct FAmmoPickup
{
    GENERATED_BODY()

    UPROPERTY(EditAnywhere)
    int32 Amount;

    UPROPERTY(VisibleAnywhere, BlueprintReadOnly)
    TObjectPtr<class AActor> Spawner;
};

struct FPlainSettings
{
    float NotReflected = 0.f;
};
"""


def _entries(root: Path, source: str, include_members: bool):
    module = _module(root)
    path = _write(module, "Config.h", source)
    found, _ = entries_in_source("cpp", source, path.as_posix(), "Source/Game/Config.h", include_members)
    return found


def test_the_same_uproperty_bundle_scores_one(tmp_path):
    entries = _entries(tmp_path, CONFIG_A, include_members=True)
    blocks = [entry for entry in entries if entry.language == "cpp-members"]
    assert len(blocks) == 3  # FWeaponConfig, FToolConfig, FAmmoPickup; FPlainSettings is out

    from dryer.shape import jaccard

    weapon, tool, ammo = blocks
    assert jaccard(weapon.fingerprints, tool.fingerprints) == 1.0
    assert jaccard(weapon.fingerprints, ammo.fingerprints) < 1.0


def test_without_the_flag_there_are_no_member_candidates(tmp_path):
    entries = _entries(tmp_path, CONFIG_A, include_members=False)
    assert all(entry.language != "cpp-members" for entry in entries)


def test_one_shared_member_is_not_a_candidate(tmp_path):
    single = """\
USTRUCT()
struct FA
{
    GENERATED_BODY()

    UPROPERTY(EditAnywhere)
    int32 Only;
};

USTRUCT()
struct FB
{
    GENERATED_BODY()

    UPROPERTY(EditAnywhere)
    int32 Only;
};
"""
    entries = _entries(tmp_path / "one", single, include_members=True)
    assert [entry for entry in entries if entry.language == "cpp-members"] == []


def test_specifier_values_are_markers_and_meta_keys_stay(tmp_path):
    differing = """\
USTRUCT()
struct FA
{
    GENERATED_BODY()

    UPROPERTY(EditAnywhere, Category="Movement")
    float A;

    UPROPERTY(meta=(ClampMin="0.0", UIMin="0.0"))
    int32 B;
};

USTRUCT()
struct FB
{
    GENERATED_BODY()

    UPROPERTY(EditAnywhere, Category="Combat")
    float C;

    UPROPERTY(meta=(ClampMin="5.0", UIMin="5.0"))
    int32 D;
};

USTRUCT()
struct FC
{
    GENERATED_BODY()

    UPROPERTY(EditAnywhere, Category="Combat")
    float E;

    UPROPERTY(meta=(ClampMin="5.0", UIMax="5.0"))
    int32 F;
};
"""
    entries = _entries(tmp_path / "meta", differing, include_members=True)
    a, b, c = (entry for entry in entries if entry.language == "cpp-members")

    from dryer.shape import jaccard

    assert jaccard(a.fingerprints, b.fingerprints) == 1.0  # only literal values differ
    assert jaccard(b.fingerprints, c.fingerprints) < 1.0  # UIMin is not UIMax


def test_a_class_with_no_uproperty_fields_is_not_a_candidate(tmp_path):
    plain = """\
UCLASS()
class APlainActor : public AActor
{
    GENERATED_BODY()

public:
    void Reset();
};
"""
    entries = _entries(tmp_path / "plain", plain, include_members=True)
    assert [entry for entry in entries if entry.language == "cpp-members"] == []


def test_the_report_names_the_two_structs_and_their_lines(tmp_path, capsys):
    module = _module(tmp_path)
    _write(module, "A.h", CONFIG_A)
    _write(module, "B.h", CONFIG_A)  # a second copy of the same file
    assert run(["--root", str(tmp_path), "--members", "--threshold", "0.99", "--min-lines", "1"]) == 0
    out = capsys.readouterr().out
    assert "B.h:2-17" in out
    assert (tmp_path / ".metrics" / "dry.edn").is_file()


def test_member_candidates_only_compare_with_each_other(tmp_path):
    """A member block is not a near-match of a function body, whatever the threshold."""

    from dryer.scan import find_duplicates

    source = CONFIG_A + "\nvoid AFoo::Tick(float Dt)\n{\n    if (Dt > 0.f) { Move(Dt); }\n}\n"
    entries, _ = _entries_raw(tmp_path, source, include_members=True)
    languages = {entry.language for entry in entries}
    assert languages == {"cpp", "cpp-members"}
    found = find_duplicates(entries, threshold=0.0)  # every pair, even disjoint ones
    # Only same-kind pairs exist: the lone function pairs with nothing.
    assert {pair.language for pair in found} == {"cpp-members"}


def _entries_raw(root: Path, source: str, include_members: bool):
    module = _module(root)
    path = _write(module, "Mixed.h", source)
    return entries_in_source("cpp", source, path.as_posix(), "Source/Game/Mixed.h", include_members)
