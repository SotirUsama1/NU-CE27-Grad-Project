# Freeze before the held-out set (C6 T016/T017, constitution §4), 2026-12-11 07:28

No commit yet (the owner commits); the frozen state is checkpoint ref `refs/c6-night/06-f5-partial-plans-pick-fail` = `f54fa1e969ea757b98224c8457bd01f2cbc95014`, and these files' sha256:

```
ed85ee3519a77ea7ef1d92c0fb3a03e37aa8a7a4db50d0167eb31865aca296eb  src/stores/agents/prompts/c5_easy.py
77b31c5ebdde341edf793a0c59ec077221be547f593a60445955a105370e3fe1  src/stores/agents/prompts/cards.py
f7a2e6e68e8dd0dcb825611520b29b38f43060247db3bfb965090d6cf21b34c5  src/stores/agents/prompts/compact.py
6685de2a3b729aa6404a90a47b3d82b26668ac8c6d6541cb22f24a748e8708c4  src/stores/agents/prompts/compact_template.py
6c124ab9a16604fb298679d2f200f5b785905aa6bacb175b4915885a17fd401d  src/stores/agents/prompts/dag_examples.py
bfc0e0e2415a5a3b9bcb50dc6098d9afa2f48ee9d99d527271576a0570bfb319  src/stores/agents/prompts/__init__.py
c1488d3f3c7dd9d5573c48d2be1ec148bba7bd072ed12f1e95929850bd2680ed  src/stores/agents/prompts/live.py
e17c648cc906c06a8627a05ffb708512ad9bd24e3e1f0e0a3a21e4036e1c0fbd  src/stores/agents/prompts/locations.py
35191c6b881f96ea0d408f34621d4a957954c54282c986441718c648a5b56e5d  src/stores/agents/prompts/planner.py
d3d9bfc2047f25489e26aa752738bfffbe768556fed2b23649e96540885417a1  src/stores/agents/prompts/planner_template.py
55a11f616dcfb3a4aa2f474d4877c55e13e10c96c1726693051809c9e3610d96  src/stores/agents/prompts/retry.py
3e8c598770c0497338629440cf2bd0fd84e78ac64a51f251d298d70d9ca172c1  src/stores/agents/prompts/supervisory.py
fbe35a9ac69ee3bdb8135e0dc810a67ffbe3f442d43b5244142f01798fa2cee5  src/stores/agents/compact/carriers.py
1a0201cb002856b7bbf9b8dba1e86014cfc687bd26b80cdba24e70b2084da39a  src/stores/agents/compact/expand.py
a1af1e91a20a991686f196757e62c2745adb1fbdbab03d7283ccf4ccce9c9a39  src/stores/agents/compact/__init__.py
e558e25f9e922071a612d0ee5f46cb9f2173f4610552217cdba64b41e38c172b  src/stores/agents/compact/read.py
523a35cf384687afcc474d79f1dc73f0a492604ccd9ece6d2f4ac1ab5f68e80a  src/stores/agents/compact/rejections.py
afc8c59e1b81ae83094178c5593281fb5b9b89cc89f939be6b414a2322ff580b  src/stores/agents/compact/rules.py
3364b31f4f463608179edc709bae1ad23eb01944c12668a863db2896a68a0476  src/stores/agents/compact/schema.py
78099a4c53d1c05acd0237cc1de5da6f1d2bf5412c4d7aa619747ac019efda14  src/stores/agents/compact/slots.py
5e598865d246dede5eb30436ec566a66bd923727a420e8f861daea2659d64e0c  benchmarks/rules/__init__.py
0aae8ee19937b2607f7a94fdf3d15a857b4e7b093cc914191bec8cacf72dcb9e  benchmarks/rules/items.py
e79527d384d1ec135562223317a034ea17741c047cc16cecc9ce7a7c1aca5950  benchmarks/rules/message.py
e9029db8afd93c43844eb834cab34cb180e9a8a1b566e2faf771c4a295543399  benchmarks/rules/planner.py
4725d08fe9ae636d4b4f1d43bb07a4f7071278c41020153c830b5c28f0abce2d  benchmarks/rules/plan.py
266d3ff20b4c3fda6bfc96312736bab9ef41bdfc949d17643be4802372ede5a4  benchmarks/rules/words.py
a18d785caa38f880a377617da57de84bf2cc288abb48728831d0535213e233b1  src/stores/llm/client.py
536442a6ea18b2a4f4d6d1d8cfebfe95325daa8c9b93a8bfab596fac01bcb08d  src/stores/llm/__init__.py
```

Combined: `bebbcdf6681eec929d2a61913434b002616dc0a7938bbc28dfd13eed049e47a1`

Model call: qwen2.5:7b-instruct (Ollama), temperature 0, JSON mode on (runs/f3-json). After this line nothing in these files changes before the held-out runs; the held-out texts are written after it.

## After the freeze (night run, checked 08:20)

Two frozen files changed afterwards, both for T022a (phase L, a box an earlier mission moved), at 07:40:57:
`compact/expand.py` and `compact/read.py` gain `moved: dict | None = None` (a PICK of a moved box goes to where
it stands). With `moved` empty the expansion is the same as at the freeze. No F6 arm ran the new code:
LLM_COMPACT's process started 07:36:29 (imports once), LLM_OLD does not read the compact format, M0/M0+ ran
before. Prompts, cards and benchmarks/rules are unchanged (`sha256sum -c` on the list above: 26 OK, 2 these).
