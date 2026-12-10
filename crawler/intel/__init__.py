"""企业商业情报与销售线索模块（Enterprise Intelligence & Lead Generation）。

子模块：
- models：情报核心表 ORM（enterprise_company 等 8 表 + intel_process_task 队列）
- extraction / entity / profile / signals：规则先行的信息抽取与信号识别
- matching / report / nlq：客户匹配评分、线索报告、自然语言解析
- llm：LLM 可插拔接口（默认规则兜底，env 启用 OpenAI 兼容 Provider）
"""
