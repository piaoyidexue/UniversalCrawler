"""志愿填报助手（advisor P0）核心逻辑包。

纯函数优先（constants/subjects/health），DB 查询函数接收 AsyncConnection/AsyncSession
由调用方注入（diagnose/recommend/purity），全部可独立单测或集成测试。
"""
