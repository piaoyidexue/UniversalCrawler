// 展示常量（与 crawler/resfinder/constants.py 对齐）。

export const PLATFORM_LABELS: Record<string, string> = {
  baidu: "百度网盘",
  quark: "夸克网盘",
  alipan: "阿里云盘",
  "115": "115 网盘",
  xunlei: "迅雷网盘",
  uc: "UC 网盘",
  tianyi: "天翼云盘",
  "123": "123 网盘",
  cmcc: "移动云盘",
  magnet: "磁力链接",
  gdrive: "Google Drive",
  onedrive: "OneDrive",
  dropbox: "Dropbox",
  direct: "官方直链",
  other: "其他",
};

// 搜索首页平台 chips 展示顺序（国内主流优先）
export const PLATFORM_CHIPS = [
  "baidu",
  "quark",
  "alipan",
  "115",
  "xunlei",
  "uc",
  "tianyi",
  "123",
  "cmcc",
  "magnet",
  "direct",
];

export const CATEGORIES = ["全部", "影视", "电子书", "软件", "课程", "音频", "其他"];

export const ALIVE_LABELS: Record<string, string> = {
  alive: "有效",
  unknown: "未验证",
  dead: "已失效",
};

export const ALIVE_COLORS: Record<string, string> = {
  alive: "success",
  unknown: "default",
  dead: "error",
};

export const CHANNEL_LABELS: Record<string, string> = {
  telegram: "Telegram 频道",
  reddit: "Reddit 社区",
  github: "GitHub 项目",
  discord: "Discord 社区",
  forum: "国内论坛",
  search_engine: "搜索引擎",
  rss: "RSS 订阅",
  blog: "博客/资源站",
  social: "社交媒体",
  netdisk_search: "网盘搜索",
  open_library: "开放资源库",
  netdisk_official: "网盘官方分享",
};