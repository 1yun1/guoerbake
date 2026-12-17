"""Agent 工作流（LangGraph 实现）。三套 Agent：
  1. IntentRouter  — 意图识别：把买家问题路由到 RAG 问答 / 售后判定 / 备注解析 / 转人工
  2. AfterSaleJudge — 售后判定：根据订单状态 + 退改规则 → 给出退款方案建议
  3. RemarkParser  — 订单备注解析：提取忌口/过敏/造型/时间 → 结构化标签
"""
