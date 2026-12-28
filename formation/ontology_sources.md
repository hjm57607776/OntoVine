# Sources for ontology updates and lessons from experience

## Where these steps run

The design discussion lists ontology modeling as item 02. The code retains step 05 from the original workflow. First, the Analyst extracts individual statements (atoms) relevant to the question from authorized material. Only after comparing new and existing records does the Organizer receive ontology candidates. The host and the existing verification process check permissions, valid versions and the location of each quotation. Search phrases help retrieve material and carry no evidentiary weight.

`ontology_candidates.select_fragment` takes the current atoms and a snapshot of classes and relations that the caller has filtered by permission and version. By default, small collections retain all definitions. Above 24 candidates, local BGE embeddings represent the atoms and quotations for comparison against names, aliases, definitions, properties, constraints and endpoints. Reciprocal rank fusion combines keyword and vector rankings. Explicit names and aliases take priority.

Callers can change the number of initial candidates or set `embed=False` for lexical retrieval alone. Encoding failures produce a warning. Ambiguous matches, parent classes, explicitly declared relation constraints and endpoints can increase the set beyond the initial limit. A size warning allows modeling to continue. Retrieval only narrows the model input. Validation still uses the complete authorized snapshot. Retrieval may miss relevant definitions in large collections.

`organizer_ontology.propose_ontology` makes a single model call. The model compares existing definitions. It can propose reusing a definition, introducing an alias, adding a subclass or separate class, or defining a relation. It can also leave a question open. Relations can include a meaning field (`含义`), which older records may omit. Different wording in definitions for the same relation name triggers review, even for close paraphrases.

The code checks references, inheritance, endpoints, explicit denials of synonymy and some clear indications of an unresolved outcome. It retains atoms even when they have no links. Existing approval and evidence requirements still apply. The checks do not establish general semantic entailment.

## Sources and adaptations

- **EDC.** See the [paper](https://aclanthology.org/2024.emnlp-main.548/) and [`schema_canonicalization.py`](https://github.com/clear-nus/edc/blob/main/edc/schema_canonicalization.py), Git blob `e76a28c19132384e3b37263adbc18543a76b1a82`, under the [MIT license](https://github.com/clear-nus/edc/blob/main/LICENSE). OntoVine's `_dense` directly adapts query matrix multiplication and descending selection from `retrieve_similar_relations`. It adds blockwise normalization, caching by definition digest, stable sorting and a common retrieval path for classes and relations. The Organizer performs open extraction, definition writing and synonym checks in that order within its existing single call. This adds no external service.
- **AutoSchemaKG.** See the [paper](https://arxiv.org/abs/2505.23628) and [`concept_generation.py`](https://github.com/HKUST-KnowComp/AutoSchemaKG/blob/main/atlas_rag/kg_construction/concept_generation.py), Git blob `d334b9febf6e642d19bb90c7347344b85ccf46ca`. We also consulted [`triple_extraction_prompt.py`](https://github.com/HKUST-KnowComp/AutoSchemaKG/blob/main/atlas_rag/llm_generator/prompt/triple_extraction_prompt.py), Git blob `8804d45e4311e4f9d8a99629faeaa4487647f6e2`. Both are under the [MIT license](https://github.com/HKUST-KnowComp/AutoSchemaKG/blob/main/LICENSE). OntoVine draws on the ideas of deriving concepts from concrete statements, distinguishing near synonyms in context and deduplicating within groups. The local implementation uses a stable deduplication order and preserves provenance. It imports neither the full graph pipeline nor the original prompts.
- **OntoExtend.** See the [paper](https://arxiv.org/abs/2607.17963) and [`rag-ontoextend.py`](https://github.com/dersuchendee/OntoExtend/blob/main/OntoExtend%20Script/rag-ontoextend.py), Git blob `cd428806c43a7823acca815d6b3b976a4156b456`. The README listed Apache 2.0. We could not obtain a root LICENSE file at the time of review. The design informed how we combine names, descriptions, property domains and ranges into retrieval text and how we extend and review a local fragment. OntoVine implements those ideas independently, copies no source code or assets from OntoExtend and makes no claim to support all OWL semantics.
- **Riverty's Lessons Learned Agent.** The [Atlassian article](https://www.atlassian.com/blog/confluence/how-confluence-agents-transform-your-business) informed how OntoVine organizes prior experience. OntoVine uses its own prompts. In the `direct_groups=True` workflow, the Analyst extracts and checks each attempt's context, action, observed result, limitations and verbatim evidence in `EXTRACT`. The `ONTOLOGY` step keeps specific assertions separate from type definitions. The `DIRECT` step prevents mixing actions and outcomes across attempts. The workflow distinguishes failure from uncertainty, leaves missing fields empty and makes experience fields optional for general knowledge. These changes add no tickets, automatic publishing, personal preferences or extra model calls.

## Replaying archived examples

`ontology_compact_archive.md` contains the exact shorter prompt used in older local examples. It is for replay only. When `memory_hub.replay` recognizes the designated SHA-256 digest of the newer prompt, it recomputes the digest of the entire historical request. It still rejects requests whose material or question differs.

`tests/test_ontology_candidates.py` uses offline test doubles to check the interface, retrieval and safeguards against incorrect reuse. These tests cannot estimate model extraction accuracy.

## EDC license

```
MIT License

Copyright (c) 2024 CLeAR

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## AutoSchemaKG license

```
MIT License

Copyright (c) 2025 HKUST-KnowComp

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
