"""中文有声书平台业务域（ab_* 表）。

首批交付：书目/有声书元数据管理、三个开放数据源采集器（LibriVox / Google Books /
Open Library）、版权合同与授权范围管理、审核状态机与默认拒绝的播放授权校验。

红线：采集器只采元数据，不下载音频；入库有声书一律 copyright_status='UNKNOWN'、
publish_status=0；播放授权必须走 LicenseService 全量校验。
"""
