# dryer

dryer finds candidate duplicate code in Clojure, Java, Go, TypeScript, Rust, Python, Swift, and C++. One run detects the language of each source file, normalizes that language's forms, and reports pairs whose structure is close enough to review.

Clojure follows [dry4clj](https://github.com/unclebob/dry4clj). Java, Go, TypeScript, Rust, and Python use the same idea on the functions and methods [crapper](https://github.com/unclebob/crapper) and [mutator](https://github.com/unclebob/mutator) already treat as one unit. Swift uses that same unit. C++ uses crapper's C++ reader, so it needs crapper installed or checked out next to dryer. A form is only compared with forms written in the same language.

The score is Jaccard similarity of structural fingerprints:

```text
score = shared fingerprints / all fingerprints seen in either form
```

A score of `1.0` means the normalized structures have the same fingerprint set. The default `--threshold 0.82` reports candidates close enough to be worth review.

These two functions score `1.0`. The names, locals, predicates, and mapped functions differ, and those incidental symbols normalize away. A default run still skips them: they are three lines, and the default minimum is four.

```clojure
(defn alpha [xs]
  (let [ys (filter odd? xs)]
    (map inc ys)))

(defn beta [items]
  (let [kept (filter even? items)]
    (map dec kept)))
```

The same shape in the other languages scores `1.0` too: the called function or method stays, and the locals do not.

```java
int alpha(int[] xs) {
  int[] ys = filter(xs, odd);
  return map(ys, inc);
}
```

```python
def beta(items):
    kept = filter(items, even)
    return map(kept, dec)
```

```swift
func alpha(xs: [Int]) -> [Int] {
    let ys = filter(xs, odd)
    return map(ys, inc)
}
```

What stays is the call or method name, the operator, and the shape of the tree. What drops out is the local name, the field name, the literal, and the keyword. A Clojure keyword call `(:kind m)` and `(:id row)` is the same shape. So is `order.total` and `row.amount`.

## Run

```bash
./dryer
```

The first run creates `.venv` and installs the tool. From a project root it walks the tree, skips `test`, `spec`, `vendor`, `node_modules`, and `target`, and writes two results:

- a report on stdout, closest match first
- `.metrics/dry.edn`, replaced on every successful analysis

```bash
./dryer src/demo src/ui          # these files and trees
./dryer --changed                # additions and edits (Git or Perforce)
./dryer billing                  # path fragment
./dryer --threshold 0.9 src
./dryer --edn --min-lines 3 src
./dryer --include-tests Source   # test files too
./dryer --members Source          # also UPROPERTY bundles (see below)
```

`--changed` asks the version control system nearest the root: a `.git` in or
above it, or a Perforce config file, whichever is closer. A Git repository
nested inside the root, such as a plugin with its own `.git` or a submodule,
shows up in the outer status as one directory, so dryer asks that repository
for its own edits too; nested repositories under skipped directories
(`ThirdParty/`, build output) are not read. When
`--changed` selects no source file, the run also exits 4 and says on stderr
that no scan ran, so an empty selection never reads as a pass. Test files
count only with `--include-tests`.

```text
--threshold N    Minimum structural similarity score, default 0.82
--min-lines N    Minimum source lines in a candidate form, default 4
--min-nodes N    Minimum normalized syntax nodes, default 20
--format F       text or edn, default text
--edn            Same as --format edn
--text           Same as --format text
--include-tests  Compare test files and test directories too
--members        Compare UPROPERTY bundles too, as their own kind
--jobs N         Read files in N processes, default one per CPU
```

Pairs are found by prefix filtering: only forms that share a rare fingerprint, and whose sizes allow the threshold, are scored. The scores are exact, so the report is the one comparing every pair would give. A sample Unreal project of 4,400 files and 20,000 functions takes under 20 seconds on 16 cores.

Normalized syntax nodes are the structural pieces left after incidental names and literals are replaced. `--min-nodes` drops forms smaller than that before comparison.

Default text output for the invoice and receipt from dry4clj. They differ by one extra binding:

```text
DUPLICATE score=0.89
  src/billing/invoice.clj:3-13
  src/billing/receipt.clj:3-14
```

`.metrics/dry.edn` is the same report dry4clj prints as EDN, with the language added:

```clojure
{:candidates
 [{:score 0.890909090909
   :language "clojure"
   :left {:file "src/billing/invoice.clj", :start-line 3, :end-line 13}
   :right {:file "src/billing/receipt.clj", :start-line 3, :end-line 14}
   :left-nodes 158
   :right-nodes 166}]}
```

## What each language compares

| Language | Candidate | Left out |
| --- | --- | --- |
| Clojure | every top-level form except `ns` | reader-conditional branches other than `:clj` |
| Java | methods with a body | constructors, abstract methods, methods inside anonymous or local classes |
| Go | functions and methods with a body | function literals stay inside the enclosing function |
| TypeScript | functions, methods, and top-level arrow functions | callbacks nested inside another function |
| Rust | functions and methods with a body | functions inside `mod tests`, and closures |
| Python | functions and methods | functions nested inside another function |
| Swift | functions and methods with a body, computed properties, and file-level closures | initializers, subscripts, protocol requirements, and closures or functions nested inside another form |
| C++ | the body of every function definition: free functions, methods, constructors, operators | `= default`, `= delete`, pure virtuals, lambdas (they stay inside their function), generated `*.generated.h` / `*.gen.cpp`, boilerplate overrides |

A Swift computed property includes a SwiftUI `body`. A method on a struct, class, actor, enum, or extension is a candidate, and so is a deinit and a protocol method that has a default body. A protocol requirement does not. A closure written inside a function stays in that function. A closure bound with `let` or `var` at file scope is its own candidate, as a top-level arrow function is in TypeScript. Argument labels stay, including the label of a trailing closure, because in Swift they are part of the call. `>=`, `!=`, `...`, and `..<` stay. Locals, field names, and literals, including `nil`, do not. An interpolated string keeps the interpolation.

C++ is read the way crapper reads it: Unreal macros are rewritten so the file parses, a project's own macros come from `.ubmode/unreal.toml`, and a function that only parses with the first branch of each `#if` is compared in that form. Only the body is compared, so a long signature does not make a one-line getter look like logic. A callee keeps its name: `Cast<T>`, `Obj->Spawn<T>` and the last name of `FMath::Max`; template arguments compare by shape. In Unreal code (a `*.uproject`, `*.uplugin` or `*.Build.cs` above the file):

- logging (`UE_LOG`, `UE_CLOG`, `UE_VLOG`...), asserts (`check`, `verify`, `ensure` and their variants) and profiling scopes (`SCOPE_CYCLE_COUNTER`, `TRACE_CPUPROFILER_EVENT_SCOPE`...) written as statements are left out, so log lines neither create nor hide a match; used inside an expression, as in `if (!ensure(X))`, each is one marker for its family
- `TEXT`, `LOCTEXT` and `NSLOCTEXT` are literals
- `GetLifetimeReplicatedProps`, `StartupModule`, `ShutdownModule`, `PostEditChangeProperty`, `PostEditChangeChainProperty`, `IsDataValid` and `GetPrimaryAssetId` are not compared. A project adds names in `.ubmode/unreal.toml`, and `// dryer:ignore` on the line above a function skips that one:

```toml
[dryer]
ignore_functions = ["RegisterConsoleCommands"]
```

Other macros, such as `DOREPLIFETIME` and `GET_MEMBER_NAME_CHECKED`, compare as calls.

With `--members`, each reflected class or struct body (`UCLASS`/`USTRUCT`/`UINTERFACE`, top-level only) becomes one extra candidate, compared only with other member blocks. A member is one `UPROPERTY` field: its specifiers as written, with argument values as markers (`Category="A"` matches `Category="B"`, `meta=(ClampMin=...)` keeps its keys), and its type and initializer by shape with names dropped. A block needs at least two reflected fields. The report names the two classes and their line ranges, which is the input for deciding they should be one shared `USTRUCT`. Test files (`*.spec.cpp`, `*Test.cpp`, `*Tests.cpp`, `Test/` and `Tests/` directories, `*Tests` modules) and the `Intermediate`, `Binaries`, `Saved`, `DerivedDataCache` and `ThirdParty` directories are skipped. A function with a parse error left in it is reported on stderr.

Clojure reader conditionals keep the `:clj` branch, as dry4clj does. Syntax-quote is kept as a `syntax-quote` form rather than expanded.

A missing or unreadable Clojure form is reported on stderr. Forms read before it are still compared. The run exits `0` after a report, `1` on a usage error or an unusable `.ubmode/unreal.toml`, and `2` on an unknown `--format`.

## Development

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
```
