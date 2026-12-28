# How graph retrieval finds earlier trials

## A reproducible example

“How can I investigate the shear stress discrepancy in batch F8?” Two separate sessions document earlier simulation trials. The trial reports mention only what changed and the error in skin friction. Reviewed assertions connect each trial to both the shear stress discrepancy and the first-layer mesh height. Each assertion retains its batch and operating conditions.

| Search mode | Results |
| --- | --- |
| Graph expansion off | Definition of the shear stress discrepancy |
| Graph expansion on | The same definition, trials A and B, and the definition of first-layer mesh height |

Trial A resolved the near-wall flow directly. After the first-layer mesh height was reduced, the relative error in skin friction fell from 9% to 4%. Trial B used wall functions. After the same adjustment, the relative error stayed at 10%. Each result links back to the report and scope in its own session (A and B correspond to `会话甲` and `会话乙` in the fixture). These two records cannot explain why the outcomes differed or establish that reducing the first-layer height always helps.

An early run also retrieved a trial that measured only computation time. Both investigations adjusted the same parameter. Restricting the direction of the second hop excluded the timing trial, a similar trial from batch F9 and a record that mentioned only the broad category of mesh settings.

The synthetic fixture in `tests/test_graph_recall.py` supplies 11 approved claims and a manually constructed reviewed ontology. It runs the real `build_graph`, `retrieve` and `expand` functions. Both runs use the same question, records and display limit of five, with vector scoring disabled to isolate graph expansion. The test calls no remote model. It cannot measure extraction quality or overall retrieval accuracy.

[Atlassian's description of Riverty's Lessons Learned Agent](https://www.atlassian.com/blog/confluence/how-confluence-agents-transform-your-business) brings together previous attempts, successes, failures, caveats and links to the original analyses. OntoVine adopts the practice of linking each trial to its evidence. The article gives no internal graph search algorithm. OntoVine imported neither the ticket workflow nor the prompts. A trial that showed no improvement still documents an attempt. A statement that the team never tried a method cannot support traversal along a relation asserting that they tried it.

## How expansion works

1. **Check the snapshot.** For each subquestion, the host passes `expand` the authorized approved claims, a graph rebuilt from those claims and the current reviewed ontology, and direct hit IDs in their original order. A mismatch in versions, full-text fingerprints, annotations or the set of available claims disables graph expansion for that query. Valid direct hits remain available. If permissions change, the host must check access again, reread the ontology and rebuild the graph. Fingerprints check consistency with a snapshot. They cannot authenticate a graph submitted by an arbitrary client.
2. **Choose starting concepts.** Match full concept names and unique aliases. A restricted alias must appear with its applicable scope. Prefer longer matches and check boundaries around English terms. If there is no literal match, start with a specific concept from the first direct hit. If there is a literal match, add another direct hit as a starting point only when it concerns the same question and a reviewed relation connects it to the matched concept.
3. **Follow reviewed affirmative relations in order of distance.** Search can proceed forward or backward. Arrows always show the original relation direction. Paths default to two hops, allow at most three and never revisit a node. A path cannot reverse direction midway. This keeps unrelated problems that share a parameter apart, at the cost of missing some valid connections that require a turn. Expansion stops at explicit parent categories. If ordinary mentions of a common concept exceed `max(12, 2 × limit)`, skip that group and keep relations with explicit evidence. The candidate limit sets traversal budgets for nodes and relations between 32 and 256.
4. **Check each step against the question, relation qualifiers and supporting claims.** If affirmative and negative assertions match on direction, relation and all qualifiers, stop following that path. `formation.grounded_scope` excludes detectable conflicts such as explicit version or batch mismatches. Results with unresolved scope remain candidates. Check every original passage and condition before using them. A path does not establish causality, transitivity or applicability.
5. **Merge and return IDs.** Deduplicate by persistent claim ID. Rank direct hits and additional graph candidates separately, then combine the disjoint lists with reciprocal rank fusion (RRF). Direct hits come first at equal rank. When expansion finds nothing new, preserve the original order. The response contains result IDs, up to three paths per result, newly added IDs and a truncation flag. The host always looks up the original text, qualifiers, versions and sources by ID in the authorized snapshot. Traversal has a fixed budget, while graph construction and snapshot checks still process the available records.

## Implementation sources

[Section 3.1 of the Zep paper](https://arxiv.org/html/2501.13956v1) combines semantic search, full-text search and graph traversal. Graphiti's [edge search](https://github.com/getzep/graphiti/blob/736cc2a1bf96a375242c94d2642b5ecb1b1fe1e2/graphiti_core/search/search.py#L341-L383) and [node search](https://github.com/getzep/graphiti/blob/736cc2a1bf96a375242c94d2642b5ecb1b1fe1e2/graphiti_core/search/search.py#L553-L589) illustrate expansion from initial hits and merging of candidates. OntoVine retains the host's keyword and vector search. Its implementation of [bounded breadth-first traversal](https://github.com/getzep/graphiti/blob/736cc2a1bf96a375242c94d2642b5ecb1b1fe1e2/graphiti_core/search/search_utils.py#L430-L502) uses in-memory adjacency lists and a queue. It introduces no graph database drivers, external model services, group permission system or temporal storage from Graphiti.

OntoVine copied [Graphiti 0.32.1's `rrf` function](https://github.com/getzep/graphiti/blob/736cc2a1bf96a375242c94d2642b5ecb1b1fe1e2/graphiti_core/search/search_utils.py#L1550-L1568) with its body unchanged. The rest of the module is original to this project. The local archive `Agent记忆学习资料/GitHub 源码/长期记忆项目/graphiti.zip` corresponds to commit `736cc2a1bf96a375242c94d2642b5ecb1b1fe1e2`. Its SHA-256 digest is `e512b3da2a5a0e5e797d5cdc0cf1cff96e574d1dbd269f0325921bbaa6b69d8d`. The archive contained no additional NOTICE file.

Run `python -B -m unittest tests.test_graph_recall -v` from the repository root to reproduce the standalone tests.

## Upstream copyright and license

Copyright 2024, Zep Software, Inc.

```text
                                 Apache License
                           Version 2.0, January 2004
                        http://www.apache.org/licenses/

   TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION

   1. Definitions.

      "License" shall mean the terms and conditions for use, reproduction,
      and distribution as defined by Sections 1 through 9 of this document.

      "Licensor" shall mean the copyright owner or entity authorized by
      the copyright owner that is granting the License.

      "Legal Entity" shall mean the union of the acting entity and all
      other entities that control, are controlled by, or are under common
      control with that entity. For the purposes of this definition,
      "control" means (i) the power, direct or indirect, to cause the
      direction or management of such entity, whether by contract or
      otherwise, or (ii) ownership of fifty percent (50%) or more of the
      outstanding shares, or (iii) beneficial ownership of such entity.

      "You" (or "Your") shall mean an individual or Legal Entity
      exercising permissions granted by this License.

      "Source" form shall mean the preferred form for making modifications,
      including but not limited to software source code, documentation
      source, and configuration files.

      "Object" form shall mean any form resulting from mechanical
      transformation or translation of a Source form, including but
      not limited to compiled object code, generated documentation,
      and conversions to other media types.

      "Work" shall mean the work of authorship, whether in Source or
      Object form, made available under the License, as indicated by a
      copyright notice that is included in or attached to the work
      (an example is provided in the Appendix below).

      "Derivative Works" shall mean any work, whether in Source or Object
      form, that is based on (or derived from) the Work and for which the
      editorial revisions, annotations, elaborations, or other modifications
      represent, as a whole, an original work of authorship. For the purposes
      of this License, Derivative Works shall not include works that remain
      separable from, or merely link (or bind by name) to the interfaces of,
      the Work and Derivative Works thereof.

      "Contribution" shall mean any work of authorship, including
      the original version of the Work and any modifications or additions
      to that Work or Derivative Works thereof, that is intentionally
      submitted to Licensor for inclusion in the Work by the copyright owner
      or by an individual or Legal Entity authorized to submit on behalf of
      the copyright owner. For the purposes of this definition, "submitted"
      means any form of electronic, verbal, or written communication sent
      to the Licensor or its representatives, including but not limited to
      communication on electronic mailing lists, source code control systems,
      and issue tracking systems that are managed by, or on behalf of, the
      Licensor for the purpose of discussing and improving the Work, but
      excluding communication that is conspicuously marked or otherwise
      designated in writing by the copyright owner as "Not a Contribution."

      "Contributor" shall mean Licensor and any individual or Legal Entity
      on behalf of whom a Contribution has been received by Licensor and
      subsequently incorporated within the Work.

   2. Grant of Copyright License. Subject to the terms and conditions of
      this License, each Contributor hereby grants to You a perpetual,
      worldwide, non-exclusive, no-charge, royalty-free, irrevocable
      copyright license to reproduce, prepare Derivative Works of,
      publicly display, publicly perform, sublicense, and distribute the
      Work and such Derivative Works in Source or Object form.

   3. Grant of Patent License. Subject to the terms and conditions of
      this License, each Contributor hereby grants to You a perpetual,
      worldwide, non-exclusive, no-charge, royalty-free, irrevocable
      (except as stated in this section) patent license to make, have made,
      use, offer to sell, sell, import, and otherwise transfer the Work,
      where such license applies only to those patent claims licensable
      by such Contributor that are necessarily infringed by their
      Contribution(s) alone or by combination of their Contribution(s)
      with the Work to which such Contribution(s) was submitted. If You
      institute patent litigation against any entity (including a
      cross-claim or counterclaim in a lawsuit) alleging that the Work
      or a Contribution incorporated within the Work constitutes direct
      or contributory patent infringement, then any patent licenses
      granted to You under this License for that Work shall terminate
      as of the date such litigation is filed.

   4. Redistribution. You may reproduce and distribute copies of the
      Work or Derivative Works thereof in any medium, with or without
      modifications, and in Source or Object form, provided that You
      meet the following conditions:

      (a) You must give any other recipients of the Work or
          Derivative Works a copy of this License; and

      (b) You must cause any modified files to carry prominent notices
          stating that You changed the files; and

      (c) You must retain, in the Source form of any Derivative Works
          that You distribute, all copyright, patent, trademark, and
          attribution notices from the Source form of the Work,
          excluding those notices that do not pertain to any part of
          the Derivative Works; and

      (d) If the Work includes a "NOTICE" text file as part of its
          distribution, then any Derivative Works that You distribute must
          include a readable copy of the attribution notices contained
          within such NOTICE file, excluding those notices that do not
          pertain to any part of the Derivative Works, in at least one
          of the following places: within a NOTICE text file distributed
          as part of the Derivative Works; within the Source form or
          documentation, if provided along with the Derivative Works; or,
          within a display generated by the Derivative Works, if and
          wherever such third-party notices normally appear. The contents
          of the NOTICE file are for informational purposes only and
          do not modify the License. You may add Your own attribution
          notices within Derivative Works that You distribute, alongside
          or as an addendum to the NOTICE text from the Work, provided
          that such additional attribution notices cannot be construed
          as modifying the License.

      You may add Your own copyright statement to Your modifications and
      may provide additional or different license terms and conditions
      for use, reproduction, or distribution of Your modifications, or
      for any such Derivative Works as a whole, provided Your use,
      reproduction, and distribution of the Work otherwise complies with
      the conditions stated in this License.

   5. Submission of Contributions. Unless You explicitly state otherwise,
      any Contribution intentionally submitted for inclusion in the Work
      by You to the Licensor shall be under the terms and conditions of
      this License, without any additional terms or conditions.
      Notwithstanding the above, nothing herein shall supersede or modify
      the terms of any separate license agreement you may have executed
      with Licensor regarding such Contributions.

   6. Trademarks. This License does not grant permission to use the trade
      names, trademarks, service marks, or product names of the Licensor,
      except as required for describing the origin of the Work and
      reproducing the content of the NOTICE file.

   7. Disclaimer of Warranty. Unless required by applicable law or
      agreed to in writing, Licensor provides the Work (and each
      Contributor provides its Contributions) on an "AS IS" BASIS,
      WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or
      implied, including, without limitation, any warranties or conditions
      of TITLE, NON-INFRINGEMENT, MERCHANTABILITY, or FITNESS FOR A
      PARTICULAR PURPOSE. You are solely responsible for determining the
      appropriateness of using or redistributing the Work and assume any
      risks associated with Your exercise of permissions under this License.

   8. Limitation of Liability. In no event and under no legal theory,
      whether in tort (including negligence), contract, or otherwise,
      unless required by applicable law (such as deliberate and grossly
      negligent acts) or agreed to in writing, shall any Contributor be
      liable to You for damages, including any direct, indirect, special,
      incidental, or consequential damages of any character arising as a
      result of this License or out of the use or inability to use the
      Work (including but not limited to damages for loss of goodwill,
      work stoppage, computer failure or malfunction, or any and all
      other commercial damages or losses), even if such Contributor
      has been advised of the possibility of such damages.

   9. Accepting Warranty or Additional Liability. While redistributing
      the Work or Derivative Works thereof, You may choose to offer,
      and charge a fee for, acceptance of support, warranty, indemnity,
      or other liability obligations and/or rights consistent with this
      License. However, in accepting such obligations, You may act only
      on Your own behalf and on Your sole responsibility, not on behalf
      of any other Contributor, and only if You agree to indemnify,
      defend, and hold each Contributor harmless for any liability
      incurred by, or claims asserted against, such Contributor by reason
      of your accepting any such warranty or additional liability.

   END OF TERMS AND CONDITIONS

   APPENDIX: How to apply the Apache License to your work.

      To apply the Apache License to your work, attach the following
      boilerplate notice, with the fields enclosed by brackets "[]"
      replaced with your own identifying information. (Don't include
      the brackets!)  The text should be enclosed in the appropriate
      comment syntax for the file format. We also recommend that a
      file or class name and description of purpose be included on the
      same "printed page" as the copyright notice for easier
      identification within third-party archives.

   Copyright [yyyy] [name of copyright owner]

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at

       http://www.apache.org/licenses/LICENSE-2.0

   Unless required by applicable law or agreed to in writing, software
   distributed under the License is distributed on an "AS IS" BASIS,
   WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
   See the License for the specific language governing permissions and
   limitations under the License.

```
