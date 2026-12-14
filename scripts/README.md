# 脚本分类

正式部署：setup.ps1、preflight.ps1、start-production.ps1、stop.ps1、backup.ps1。
开发及验收：start.ps1、test-isolated.ps1、smoke_test.py、phase2_smoke.py、phase2_match_smoke.py、check_database.py、ensure_structure.py。
业务自动化：idp-auto.ps1（可能触发真实请求，必须授权并遵守门禁）。
历史诊断：phase1111_*、inspect_phase3_9_*、verify_phase*。
历史数据修复：cleanup_phase3_9_e2e_data.py、restore_phase3_9_pre_e2e_database.py；不得作为部署步骤执行。

保留现有位置以兼容历史引用；客户部署仅使用正式部署入口。历史脚本须人工审查后使用。
