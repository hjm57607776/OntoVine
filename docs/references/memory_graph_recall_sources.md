# 知识关联怎样帮助找回以前试过的办法

## 先看一个能复现的结果

问题是“批次 F8，剪切应力偏差怎么查？”。两次试算各有独立原始会话，正文都只写了改动和摩阻误差。已核说法把这两次尝试各自连接到“剪切应力偏差”和“首层网格高度”，保留各自的批次和工况。

| 检索条件 | 实际找回的内容 |
| --- | --- |
| 关闭图查询 | 只有剪切应力偏差的定义 |
| 开启图查询 | 原定义、甲试验、乙试验、首层网格高度的定义 |

甲试验采用贴壁解析，减小首层网格高度后，摩阻相对误差从 9% 降到 4%。乙试验使用壁面函数，减小首层网格高度后，摩阻相对误差仍为 10%。甲、乙各自回到“会话甲”和“会话乙”的试验正文及试验范围。仅凭这两条记录不能推出不同结果的原因，更不能说减小首层高度必然有效。

首轮还找回了只测计算用时的试验，原因是两个问题都调过同一个参数。收紧二跳方向后，计时试验、批次 F9 的同类试验、只提到网格设置的大类记录都没有进入结果。

这是 `tests/test_graph_recall.py` 的合成材料。11 条正式判断，人工构造已核本体，调用真实的 `build_graph`、`retrieve` 和 `expand`。同一问题、同一批记录、相同的展示上限 5，两次均关闭向量分数，单独比较图扩展的影响。没有调用网络模型，结果不能用来评价模型提取质量或整体检索准确率。

[Atlassian 介绍的 Riverty Lessons Learned](https://www.atlassian.com/blog/confluence/how-confluence-agents-transform-your-business) 把先前做过的尝试、有效和无效的结果、注意点与原分析链接放在一起，便于处理新的相似问题。这里借用了回到每次试验原证据的做法。文章没有给出内部图搜索算法。没有搬入工单流程，也没有复制其提示词。试验未改善可以作为一项已经观察到的结果被找回。“没有试过这种方法”则不能沿用“试过这种方法”的关系查下去。

## 如何检索

1. 宿主把每个分问、授权可用的正式判断、从同一批判断和当前已核本体重建的图、按原检索顺序排列的直接命中编号交给 `expand`。同一批判断的版本、全文指纹、附注或可用集合与图不一致时，本轮停用图，保留有效初搜结果。权限变化必须重新查权限、读本体、建图。指纹是快照校验，不能用来验证任意客户端提交的图。
2. 先匹配概念全称和唯一别名。有限定的别名必须与适用范围一起出现。最长词优先，英文核对符号边界。没有字面命中时，从第一条直接命中的具体概念出发。有字面命中时，只有另一个同题命中能以已核关系对上入口，才补充初搜起点。
3. 按距离由近到远找已核肯定关系。正向和反向都能走，箭头始终显示原关系方向。默认走两步，最多三步，每条路不重复访问同一节点。单条路径中途不能反向，避免两个不同问题只因使用了同一参数而互相串入。可能漏掉确有联系但需要转向的答案。明确的父类不扩散，高频概念的普通提及超出 `max(12, 2 × limit)` 时跳过该组，保留有明确依据的关系。节点和关系的遍历预算随候选上限调整，在 32 到 256 之间。
4. 带着问题、所经关系的限定和支撑判断逐步核对。相同方向、相同关系、完全相同限定同时有肯定和否定说法时，暂停这条路。复用 `formation.grounded_scope` 排除可判断的版本、批次等显式冲突。未能对齐的范围仍然只是候选，使用前还要核对全部原句和条件。路径没有证明因果、可传递性或适用性。
5. 按持久判断编号去重，初搜结果与新增图候选分别排名，再交给 RRF 排序。两个列表互斥且初搜在先，同名次优先初搜。没有新增命中时保留原顺序。返回编号、每条至多三条路径、新增编号和截断标记。原句、限定、版本和出处始终由宿主从授权快照按编号取出。图遍历有界，建图和核对快照仍需要处理本次可用的记录。

## 借用了哪些实现

[Zep 论文 §3.1](https://arxiv.org/html/2501.13956v1) 将语义、全文与图遍历组合起来。[Graphiti 的边搜索](https://github.com/getzep/graphiti/blob/736cc2a1bf96a375242c94d2642b5ecb1b1fe1e2/graphiti_core/search/search.py#L341-L383) 和 [节点搜索](https://github.com/getzep/graphiti/blob/736cc2a1bf96a375242c94d2642b5ecb1b1fe1e2/graphiti_core/search/search.py#L553-L589) 给出了从初搜结果出发再扩展、合并候选的方法。本地沿用宿主已有的关键词和向量检索，参考其 [有界广度优先遍历](https://github.com/getzep/graphiti/blob/736cc2a1bf96a375242c94d2642b5ecb1b1fe1e2/graphiti_core/search/search_utils.py#L430-L502)，用内存邻接表和队列重新实现。没有引入图数据库驱动、外部模型服务及其组权限和时态存储。

[Graphiti 0.32.1 的 rrf 函数](https://github.com/getzep/graphiti/blob/736cc2a1bf96a375242c94d2642b5ecb1b1fe1e2/graphiti_core/search/search_utils.py#L1550-L1568) 直接复制，函数体未修改。模块其余部分为本项目实现。版本取自本地 `Agent记忆学习资料/GitHub 源码/长期记忆项目/graphiti.zip`，提交 `736cc2a1bf96a375242c94d2642b5ecb1b1fe1e2`，归档 SHA256 为 `e512b3da2a5a0e5e797d5cdc0cf1cff96e574d1dbd269f0325921bbaa6b69d8d`。归档中没有额外的 NOTICE 文件。

在原型目录执行 `python -B -m unittest tests.test_graph_recall -v` 可重现独立测试。

## 上游版权与许可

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
