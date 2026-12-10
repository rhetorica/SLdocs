# LSL test cases

Each file here holds the claims of one page in `../html/`, written as LSL to run in world and the value the page
says it gives. [Bunseki](https://github.com/rhetorica/bunseki)'s `bunseki lsltest` runs them on a prim of the test
avatar's own, on each VM (LSO `lsl2`, `mono`, and LSL compiled for `luau`), and records what the grid does.

```
bunseki lsltest check lsl/tests/llAbs.toml        # read and lint, no grid
bunseki lsltest gen lsl/tests/llAbs.toml --vm mono   # the script it would save
bunseki lsltest run lsl/tests/llAbs.toml --out lsl/results/<run>.jsonl
```

## Writing a case file

`<page>.toml`, named after the page. One `[[claim]]` per sentence of the page that can be tested, quoting it in
`text`; under it, one `[[claim.case]]` per check:

```toml
page = "llList2Integer"
# vms = ["lsl2", "mono", "luau"]   (the default)
# globals = '''...'''               LSL globals and functions for this file's scripts
# allow = []                        functions the lint should let through (see below)

[[claim]]
id = "out-of-range"
text = "If index describes a location not in src then zero is returned."

[[claim.case]]
id = "past-end"
expr = 'llList2Integer([1, 2, 3], 3)'
expect = { integer = 0 }
```

- **`expr`** cases are one expression and its documented value: `expect = { integer = 0 }`, `{ float = 0.5 }`,
  `{ float = "nan" }`, `{ string = "a" }`, `{ key = "..." }`, `{ vector = [1, 2, 3] }`,
  `{ rotation = [0, 0, 0, 1] }`, `{ list = [{ integer = 1 }, { string = "a" }] }`. Floats compare exactly, as
  32-bit values; `tol = 0.0001` allows a difference. `setup` holds statements to run first. With `type` and no
  `expect` the value is only recorded. `expect = { error = "Math Error" }` (with `type`) expects a runtime error.
- **`script`** cases are whole scripts, for events and states. They report with
  `t_result("name", t_i(value))` (`t_f`, `t_s`, `t_k`, `t_v`, `t_r`, `t_l` for the other types), ask the runner
  to `t_wait("touch")` (or `sit`, `stand`), end with `t_end()`, and list `results = { name = { integer = 1 } }`.
- **`compile`** cases check the compiler: a snippet, `compiles = false`, and `error = "text of the message"`.
- A claim that can't be tested here says why in `untestable = "..."` instead of having cases.
- Quote LSL in single-quoted TOML strings (`'...'`), so its double quotes need no escaping.

Use literal values from the page where it gives them, and add the edge cases the sentence implies. A value the
page doesn't state (how the compiler reads a literal, an unspecified rounding) is recorded with `type` rather than
guessed.

## The lint

Test scripts stay to the avatar's own business, as the Scripted Agent Policy asks: no public chat, IMs, dialogs,
e-mail, web requests, giving, paying, permissions, sensing other avatars or touching the land. A file that needs one
of these names it in `allow`, which a reviewer should question.

## Results

`bunseki lsltest run --out` writes one JSON object a line, per case and VM: the verdict (`pass`, `fail`, `error`,
`compile-error`, `timeout`, `recorded`, `untestable`), the expected and actual values (floats as exact hex), and
where it ran (simulator version and channel, region, time, the VM's memory limit). They belong in `../results/`,
unedited.
