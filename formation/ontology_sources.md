# 动态本体与经验输入的来源和复用范围

## 程序中的位置

按业务讨论编号为第 02 项，程序保留历史工作流中的第 05 步。分析员先从获准材料提取与本题有关的原子，核对新旧记录后，整理员才收到候选本体。授权、有效版本和原话定位由宿主与原有核验流程负责。查询短语只帮助检索，不能作为证据。

`ontology_candidates.select_fragment` 接收本题原子和调用方已经筛选权限、版本的类与关系快照。小库默认保留全部定义。超过 24 个候选时用本地 BGE 编码原子和引文，对照名称、别名、定义、属性、约束、端点，用关键词与向量的倒数排名合并候选。显式名称和别名优先。调用方能调节种子数，设置 embed=False 可只用词面检索。编码失败有警告。歧义项、父类、显式声明的关系约束和端点可超过种子数，数量提醒不阻止建模。召回只能缩小模型输入，程序仍按完整已授权快照校验。大库没有完整召回保证。

`organizer_ontology.propose_ontology` 保留单轮模型调用。模型比较已有定义，提出复用、别名、子类、独立类别、关系或保留疑问。关系可以带“含义”，旧记录可缺省。定义文字不一致即暂缓同名关系，近义改写因此可能需要复核。程序检查引用、继承、端点、显式否认同义和部分明确结果待定的线索。未形成连线的原子依然保留，原有审批与证据边界继续生效。本次没有实现通用语义蕴涵判定。

## 可核验的直接来源

- [EDC 论文](https://aclanthology.org/2024.emnlp-main.548/) 和 [schema_canonicalization.py](https://github.com/clear-nus/edc/blob/main/edc/schema_canonicalization.py)，Git 文件对象 e76a28c19132384e3b37263adbc18543a76b1a82。[MIT](https://github.com/clear-nus/edc/blob/main/LICENSE)。在 _dense 直接改写 retrieve_similar_relations 的查询矩阵乘法及降序选取逻辑，加入分块归一化、定义摘要缓存、稳定排序、类和关系共用检索。保留先开放提取、再写清定义、最后核对同义项的顺序。这里合并到现有整理员的一次调用，不引入外部服务。
- [AutoSchemaKG 论文](https://arxiv.org/abs/2505.23628) 和 [concept_generation.py](https://github.com/HKUST-KnowComp/AutoSchemaKG/blob/main/atlas_rag/kg_construction/concept_generation.py)，Git 文件对象 d334b9febf6e642d19bb90c7347344b85ccf46ca。另核对 [triple_extraction_prompt.py](https://github.com/HKUST-KnowComp/AutoSchemaKG/blob/main/atlas_rag/llm_generator/prompt/triple_extraction_prompt.py)，Git 文件对象 8804d45e4311e4f9d8a99629faeaa4487647f6e2。[MIT](https://github.com/HKUST-KnowComp/AutoSchemaKG/blob/main/LICENSE)。借鉴从具体陈述归纳概念、按上下文区分近义、分组去重，改用稳定的去重顺序并保留出处。未移植其完整图流水线和原始提示词。
- [OntoExtend 论文](https://arxiv.org/abs/2607.17963) 和 [rag-ontoextend.py](https://github.com/dersuchendee/OntoExtend/blob/main/OntoExtend%20Script/rag-ontoextend.py)，Git 文件对象 cd428806c43a7823acca815d6b3b976a4156b456。README 标示 Apache 2.0，查阅时没有获取到仓库根目录 LICENSE。仅参考把名称、描述、属性定义域和值域组成检索文本、在局部片段上扩展并复核的设计。代码独立实现，未复制其源码及资源，未宣称实现全部 OWL 语义。
- [Atlassian 官方文章的 Riverty’s Lessons Learned Agent 小节](https://www.atlassian.com/blog/confluence/how-confluence-agents-transform-your-business)。只借鉴经验整理逻辑，未复制其提示词。正式写入路径 direct_groups=True 在 EXTRACT 让分析员提取和复核各次尝试的情境、动作、实际结果、限制和原话依据，在 ONTOLOGY 保留具体说法与类型定义的界线，在 DIRECT 防止混配不同尝试。失败与不确定分别保留，缺项不补，不对普通知识强制经验字段。没有增加工单、自动发布、个人偏好或额外模型调用。

`ontology_compact_archive.md` 是本地旧样例实际使用的精简提示词，仅供回放。memory_hub.replay 识别新版本提示词的指定 SHA256 后重新计算历史请求完整摘要。材料或问题不同仍拒绝套用。测试见 tests/test_ontology_candidates.py，离线替身验证接口、检索和防误用规则，不能据此推断模型抽取准确率。

## EDC 许可原文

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

## AutoSchemaKG 许可原文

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
