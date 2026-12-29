/* ---- Bilingual UI Engine (zh-CN / en) ---- */
(function () {
  const LANG_KEY = 'prisvest-lang';
  const HAS_CJK_RE = /[\u4e00-\u9fff]/;
  const TRIGGER_RE = /[\u4e00-\u9fff（）「」【】、。，；：]/;
  const SKIP_TAGS = { SCRIPT: 1, STYLE: 1, CODE: 1, PRE: 1, TEXTAREA: 1, INPUT: 1 };
  const ATTR_NAMES = ['placeholder', 'title', 'aria-label', 'data-tip'];

  const CAT_MAP = {
    '娱乐/医疗/其他': 'Other/Health',
    '宠物/娱乐/其他': 'Pets/Other',
    '宠物/娱乐': 'Pets/Fun',
    '通勤交通': 'Transport',
    '水电燃气': 'Utilities',
    '网购日用': 'Shopping',
    '订阅服务': 'Subscriptions',
    '人情往来': 'Gifts & Social',
    '差旅报销': 'Reimbursement',
    '代付回款': 'Repayment Offset',
    '其他收入': 'Other Income',
    '汽车养车': 'Auto',
    '运动健身': 'Fitness',
    '服饰美容': 'Apparel & Beauty',
    '数码家电': 'Tech & Home',
    '亲子家庭': 'Family & Kids',
    '商业保险': 'Insurance',
    '房租': 'Rent',
    '住房': 'Housing',
    '餐饮': 'Dining',
    '水电': 'Utilities',
    '通讯': 'Telecom',
    '交通': 'Transport',
    '购物': 'Shopping',
    '日用': 'Daily',
    '娱乐': 'Entertainment',
    '医疗': 'Health',
    '学习': 'Learning',
    '旅行': 'Travel',
    '宠物': 'Pets',
    '其他': 'Other',
    '工资': 'Salary',
    '还款': 'Repayment',
    '退款': 'Refund',
    '内部划转': 'Internal Transfer',
    '充值': 'Top-up',
    '其他款项': 'Other Deposit',
  };

  const CAT_KEYS_SORTED = Object.keys(CAT_MAP).sort((a, b) => b.length - a.length);
  const CAT_TOKEN_RE = new RegExp(CAT_KEYS_SORTED.map(k => k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|'), 'g');

  function _trCatToken(name) {
    const t = String(name || '').trim();
    return Object.prototype.hasOwnProperty.call(CAT_MAP, t) ? CAT_MAP[t] : t;
  }

  function _trCatList(str) {
    return String(str || '').replace(CAT_TOKEN_RE, m => CAT_MAP[m] || m);
  }

  function _trUnit(u) {
    const t = String(u || '').trim();
    return t === '元' ? 'CNY' : t;
  }

  function _trPeriod(p) {
    return String(p || '').replace(/(\d{4})年0?(\d{1,2})月/g, (_, y, m) => `${y}-${String(m).padStart(2, '0')}`);
  }

  function _tryTrCatSlash(s) {
    if (!s.includes('/') || s.includes(' ')) return null;
    const parts = s.split('/');
    if (parts.length < 2 || parts.length > 4) return null;
    if (parts.every(p => Object.prototype.hasOwnProperty.call(CAT_MAP, p.trim()))) {
      return parts.map(p => CAT_MAP[p.trim()]).join('/');
    }
    return null;
  }

  function _tryTrCatAmountList(s) {
    if (!s.includes(' / ')) return null;
    const parts = s.split(/\s+\/\s+/);
    const rx = /^([^\s]+)\s+((?:HK|NT|S|A|C)?[$¥€£][\d,.]+)$/;
    if (!parts.every(p => {
      const m = p.match(rx);
      return m && Object.prototype.hasOwnProperty.call(CAT_MAP, m[1]);
    })) return null;
    return parts.map(p => {
      const m = p.match(rx);
      return `${CAT_MAP[m[1]]} ${m[2]}`;
    }).join(' / ');
  }

  const ASSET_CLASS_MAP = {
    '国内权益': 'Domestic Equity',
    '海外权益': 'Global Equity',
    '权益': 'Equity',
    '债券': 'Bond',
    '黄金': 'Gold',
    '现金': 'Cash',
    '其他': 'Other',
  };

  function _trAssetClass(name) {
    const t = String(name || '').trim();
    return Object.prototype.hasOwnProperty.call(ASSET_CLASS_MAP, t) ? ASSET_CLASS_MAP[t] : t;
  }

  const RADAR_NAME_MAP = {
    '标普500': 'S&P 500',
    '纳指100': 'Nasdaq 100',
    '日经225': 'Nikkei 225',
    '德国DAX': 'DAX',
  };

  function _trRadarName(name) {
    const t = String(name || '').trim();
    return Object.prototype.hasOwnProperty.call(RADAR_NAME_MAP, t) ? RADAR_NAME_MAP[t] : t;
  }

  const INDEX_NAME_MAP = {
    '沪深300': 'CSI 300',
    '中证红利': 'CSI Dividend',
    '中证500': 'CSI 500',
    '上证50': 'SSE 50',
    '标普500': 'S&P 500',
    '纳斯达克': 'Nasdaq',
    '恒生指数': 'Hang Seng',
    '中证全债': 'CSI Bond',
  };

  function _trProviderName(name) {
    const map = {
      'QQ 邮箱': 'QQ Mail',
      '网易 163 邮箱': '163 Mail',
      '网易 126 邮箱': '126 Mail',
      '自定义 IMAP': 'Custom IMAP',
    };
    return map[name] || name;
  }

  function _trPlatformName(name) {
    const map = {
      '微信支付': 'WeChat Pay',
      '支付宝': 'Alipay',
      '银行卡': 'Bank Card',
      '建设银行': 'CCB Bank',
      '手动记账': 'Manual',
    };
    return map[name] || name;
  }

  function _trQdiiStatus(st) {
    const s = String(st || '').trim();
    if (!s || s === '未知') return 'Unknown';
    if (s === '开放申购') return 'Open';
    if (s === '暂停申购') return 'Paused';
    if (s === '暂停大额申购') return 'Capped';
    if (s === '封闭期' || s.includes('封闭')) return 'Closed';
    if (s.includes('暂停')) return 'Paused';
    return s;
  }

  function _trQdiiSummary(raw) {
    const s = String(raw || '').trim();
    let m;
    // Closed radar
    if ((m = s.match(/^(.+?)\s*暂未达标（(.+)）$/))) {
      const lbl = _trRadarName(m[1]);
      const inner = m[2].split(/\s*·\s*/).map(part => {
        let pm;
        if (part === '场外全暂停') return 'CN QDII paused';
        if ((pm = part.match(/^场外最高\s+(.+?)\s+(\d+)\s*元\/天$/))) {
          return `Best CN QDII ${pm[1]} ¥${pm[2]}/day`;
        }
        if ((pm = part.match(/^场内最低溢价\s+(.+?)\s+([+\-−]?[\d.]+%)（未含隔夜波动）$/))) {
          return `Lowest ETF prem. ${pm[1]} ${pm[2]} (excl. overnight)`;
        }
        if ((pm = part.match(/^场内最低溢价\s+(.+?)\s+([+\-−]?[\d.]+%)$/))) {
          return `Lowest ETF prem. ${pm[1]} ${pm[2]}`;
        }
        if (part === '场内溢价待查') return 'ETF prem. pending';
        return part;
      }).join(' · ');
      return `${lbl}: below threshold (${inner})`;
    }
    // Open radar
    if ((m = s.match(/^(.+?)\s*出现买入窗口：(.+)$/))) {
      const lbl = _trRadarName(m[1]);
      const inner = m[2].split(/\s*；\s*/).map(part => {
        let pm;
        if ((pm = part.match(/^场外达标：(.+)$/))) {
          const items = pm[1].split('、').map(it =>
            it.replace(/不限额/g, 'no limit').replace(/≥(\d+)元\/天/g, '≥¥$1/day')
          ).join(', ');
          return `CN QDII open: ${items}`;
        }
        if ((pm = part.match(/^场内低溢价：(.+?)（场内下单前确认实时\s*IOPV）$/))) {
          return `Low ETF prem.: ${pm[1].split('、').join(', ')} (check live IOPV)`;
        }
        if ((pm = part.match(/^场内低溢价：(.+)$/))) {
          return `Low ETF prem.: ${pm[1].split('、').join(', ')}`;
        }
        return part;
      }).join('; ');
      return `${lbl}: buy window open — ${inner}`;
    }
    // Error radar
    if ((m = s.match(/^(.+?)\s*暂时获取失败：(.+)$/))) {
      return `${_trRadarName(m[1])}: fetch failed (${m[2]})`;
    }
    if ((m = s.match(/^(.+?)\s*雷达$/))) {
      return `${_trRadarName(m[1])} Radar`;
    }
    return s;
  }

  function _trAllocParts(txt) {
    return String(txt || '').replace(/([^\d\s/+]+)\s*([\d,.]+%?)/g, (_, name, num) => `${_trAssetClass(name)} ${num}`);
  }

  function _trMailGuideStep(s) {
    return EXACT[s] || s;
  }

  function _trOffsetList(s) {
    return String(s || '')
      .replace(/已对冲差旅报销\s*/g, 'Reimb. offset ')
      .replace(/差旅报销\s*/g, 'Reimb. ')
      .replace(/报销\s*/g, 'Reimb. ')
      .replace(/代付回款\s*/g, 'Offset ')
      .replace(/回款\s*/g, 'Offset ')
      .replace(/、/g, ', ');
  }

  // Stage 1: Exact match dictionary (UI labels, buttons, tooltips, split nodes, guides)
  const EXACT = {
    // Split-node punctuation & tiny fragments
    '（': ' (',
    '）': ')',
    '。': '.',
    '(': '(',
    ')': ')',
    '元': 'CNY',
    '元）': 'CNY)',
    '/月，0 关闭）': '/mo, 0 = off)',
    '/月)': '/mo)',
    '/月）': '/mo)',
    '/天)': '/day)',
    '）· 展开可单条恢复': ') · expand to restore',
    '的微信 / 支付宝 / 银行卡账单，再按月增量补充。支持 CSV / XLSX / PDF / 加密 ZIP。':
      'of WeChat Pay / Alipay / bank statements first, then import monthly updates (CSV / XLSX / PDF / encrypted ZIP).',
    '本月行动 ·': 'Monthly Action ·',
    '过去一年': 'past 12 months',
    '有': '',
    '共': '',
    '基金': 'Fund',
    '代码': 'Code',
    '现价': 'Price',
    '状态/限额': 'Status / Limit',
    '较上日净值溢价': 'Prem. vs NAV',
    '展开明细': 'Details',
    '缺': 'Missing',
    '月份': 'Month',
    '少': 'Low',
    '多': 'High',
    '一': 'Mon',
    '二': 'Tue',
    '三': 'Wed',
    '四': 'Thu',
    '五': 'Fri',
    '六': 'Sat',
    '日': 'Sun',
    '文件': 'File',
    '行数': 'Rows',
    '新增': 'Added',
    '核对': 'Matched',
    '重复': 'Dup',
    '恢复': 'Restore',
    '编辑': 'Edit',
    '移除': 'Remove',
    '忽略': 'Ignore',
    '选择': 'Select',
    '失败': 'Failed',
    '不限': 'No cap',
    '静态': 'Static',
    '示例': 'Demo',
    '未知': 'Unknown',
    '已改': 'Edited',
    '异常': 'Spike',
    '估': 'Est.',
    '超': 'Over',
    '缺 ': 'Under ',
    '暂停': 'Paused',
    '封闭': 'Closed',
    '封闭期': 'Closed',
    '开放申购': 'Open',
    '暂停申购': 'Paused',
    '暂停大额申购': 'Capped',
    '不限额': 'No limit',
    '待办': 'To-do',
    '对账': 'Reconcile',
    '消费': 'Spending',
    '提醒': 'Alert',
    '雷达': 'Radar',
    '充值': 'Top-up',
    '银行流水': 'Bank stmt',
    '其他款项': 'Other deposit',
    '未设置': 'Not set',
    '暂难达标': 'Unlikely',
    '已达标': 'Reached',
    '当前基准': 'Baseline',
    '同基准': 'Same as base',
    '隐藏': 'Hide',
    '显示密码': 'Show password',
    '隐藏密码': 'Hide password',
    '删除行': 'Remove row',
    '删除该项': 'Remove item',
    '删除分类': 'Delete category',
    '中文': 'Chinese',
    '简体中文': 'Simplified Chinese',
    '本地配置': 'Local',
    '本地模式': 'Local',
    '演示数据': 'Demo data',
    '储蓄目标': 'Savings Goal',
    '内置参考': 'Built-in ref',
    '已配定投': 'DCA set',
    '固定金额定投': 'Fixed DCA',
    '暂停债券定投': 'Pause bond DCA',
    '大盘估值参考': 'Market Valuation',
    '可选': 'Optional',
    '（须为 100%）': ' (must total 100%)',
    '（含医疗）': ' (incl. medical)',
    '（含医保）': ' (incl. medical)',
    '（按可储蓄额等比缩减）': ' (scaled to savings)',
    '（已配置计划，可按上方建议暂缓债券）': ' (plan set — consider pausing bond buys)',
    '（保留最近 14 天）': ' (keeps last 14 days)',
    '（未含隔夜波动）': ' (excl. overnight)',
    '（场内下单前确认实时 IOPV）': ' (check live IOPV)',
    '· 已对冲报销/回款': '· net of reimb./offsets',
    '· 应急金': '· Cash',
    '· 月定投': '· DCA',
    '项持仓 · 投资': ' holdings · Invested',
    '近 12 个月记账实际': 'Last 12 mo actual',

    // Page titles
    '欢迎使用 · Prisvest': 'Welcome · Prisvest',
    'Prisvest · 棱镜资产': 'Prisvest · Portfolio',
    '记账 · Prisvest': 'Ledger · Prisvest',

    // Sidebar & global chrome
    '投资': 'Invest',
    '记账': 'Ledger',
    '设置': 'Settings',
    '数据备份': 'Backup',
    '检查更新': 'Updates',
    '隐私': 'Privacy',
    '显示': 'Show',
    '深色': 'Dark',
    '浅色': 'Light',
    '跟随系统': 'System',
    '今日已更新': 'Updated today',
    '离线': 'Offline',
    '点击查看数据状态与快捷键 (?)': 'Click for status & shortcuts (?)',
    '启用投资模块、默认首页与外观主题': 'Investment module, default home & theme',
    '导出或恢复全应用本地数据备份': 'Export or restore local backup ZIP',
    '检查软件更新': 'Check for updates',
    '防肩窥：模糊页面金额，不限制数据导出 (P)': 'Privacy blur: hides amounts on screen (P)',
    '切换深浅色主题 (D)': 'Toggle theme (D)',
    '最小化': 'Minimize',
    '最大化': 'Maximize',
    '行情更新：': 'Quotes updated: ',
    '最新净值日：': 'Latest NAV date: ',
    '已导入月份：': 'Imported months: ',
    '本地每日备份：': 'Daily local backup: ',
    '暂无更新记录': 'No update log yet',
    '数据更新时间': 'Last updated',
    '触发行情/止盈提醒': 'Market / take-profit alert triggered',
    'QDII 雷达出现买入窗口': 'QDII radar buy window open',

    // Common buttons & dialogs
    '完成': 'Done',
    '关闭': 'Close',
    '取消': 'Cancel',
    '保存': 'Save',
    '保存并应用': 'Save & Apply',
    '保存修改': 'Save Changes',
    '保存并启用': 'Save & Enable',
    '知道了': 'Got it',
    '确认': 'Confirm',
    '确认操作': 'Confirm',
    '确认恢复': 'Confirm Restore',
    '确认撤销': 'Confirm Undo',
    '确认移除': 'Confirm Remove',
    '确认清空': 'Confirm Clear',
    '确认删除': 'Confirm Delete',
    '重置': 'Reset',
    '清空': 'Clear',
    '清空全部': 'Clear All',
    '删除': 'Delete',
    '添加': 'Add',
    '撤销': 'Undo',
    '说明': 'Info',
    '加载中…': 'Loading…',
    '查询中…': 'Looking up…',
    '正在查询名称…': 'Looking up name…',
    '保存中...': 'Saving...',
    '保存中…': 'Saving…',
    '检测雷达中...': 'Checking radars...',
    '刷新中…': 'Refreshing…',
    '导入中…': 'Importing…',
    '拉取中…': 'Syncing…',
    '恢复中…': 'Restoring…',
    '解密中…': 'Unlocking…',
    '正在初始化…': 'Initializing…',
    '正在解析导入…': 'Parsing & importing…',
    '正在保存…': 'Saving…',
    '正在重启…': 'Restarting…',
    '正在测试 IMAP 只读连接…': 'Testing read-only IMAP connection…',
    '正在抓取行情与净值…': 'Fetching quotes & NAVs…',
    '无': 'None',
    '网络异常': 'Network error',
    '未知错误': 'Unknown error',
    '操作失败': 'Action failed',
    '保存失败': 'Save failed',
    '保存失败：': 'Save failed: ',
    '加载失败': 'Load failed',
    '加载失败：': 'Load failed: ',
    '更新失败': 'Update failed',
    '更新失败：': 'Update failed: ',
    '导入失败': 'Import failed',
    '导入失败：': 'Import failed: ',
    '解密失败': 'Unlock failed',
    '解密导入失败': 'Unlock & import failed',
    '拖拽导入失败：': 'Drop import failed: ',
    '读取文件失败：': 'File read failed: ',
    '恢复失败': 'Restore failed',
    '恢复失败：': 'Restore failed: ',
    '恢复备份失败：': 'Backup restore failed: ',
    '撤销失败': 'Undo failed',
    '撤销失败：': 'Undo failed: ',
    '移除失败': 'Remove failed',
    '移除失败：': 'Remove failed: ',
    '删除失败': 'Delete failed',
    '删除失败：': 'Delete failed: ',
    '添加失败': 'Add failed',
    '添加失败：': 'Add failed: ',
    '清除失败': 'Clear failed',
    '清除失败：': 'Clear failed: ',
    '连接失败': 'Connection failed',
    '测试失败：': 'Test failed: ',
    '拉取失败': 'Sync failed',
    '拉取失败：': 'Sync failed: ',
    '批量修改失败': 'Bulk update failed',
    '批量修改失败：': 'Bulk update failed: ',
    '调换顺序失败：': 'Reorder failed: ',
    '导出失败': 'Export failed',
    '备份导出失败：': 'Backup export failed: ',
    '打开文件夹失败：': 'Could not open folder: ',
    '无法打开文件夹': 'Cannot open folder',
    '切换币种失败：': 'Currency switch failed: ',
    '读取汇率失败': 'Failed to load FX rates',
    '刷新汇率失败：': 'FX refresh failed: ',
    '刷新失败：': 'Refresh failed: ',
    '跳过失败：': 'Skip failed: ',
    '初始化失败': 'Setup failed',
    '持仓保存失败': 'Failed to save holdings',
    '设置保存失败': 'Failed to save settings',
    '雷达保存失败': 'Failed to save radars',
    '读取邮箱配置失败': 'Failed to load mail config',
    '读取邮箱配置失败：': 'Failed to load mail config: ',
    '读取待处理账单失败': 'Failed to load pending bills',
    '操作失败：': 'Action failed: ',
    '已复制到剪贴板': 'Copied to clipboard',
    '已启用投资模块': 'Investment module enabled',
    '已切换为纯记账模式（已有持仓数据已保留）': 'Switched to Ledger-only mode (holdings kept)',
    '已改为「记账 → 投资」（启动默认打开记账）': 'Order set to Ledger → Invest (opens Ledger)',
    '已改为「投资 → 记账」（启动默认打开投资）': 'Order set to Invest → Ledger (opens Invest)',
    '已恢复自动汇率': 'Reset to auto FX rates',
    '已保存自定义汇率并重算': 'Custom FX rates saved & recalculated',
    '汇率已更新并重新折算': 'FX rates refreshed & recalculated',
    '行情已自动更新': 'Quotes updated automatically',
    '刚刚已更新，请几秒后再试': 'Just updated — wait a few seconds',
    '已新增基金': 'Holding added',
    '已更新应急金': 'Emergency cash updated',
    '已更新负债': 'Debt updated',
    '已保存校准': 'Reconciliation saved',
    '已忽略本月对账提醒': 'Reconcile alert dismissed for this month',
    '已忽略该固定支出提醒': 'Recurring alert ignored',
    '已恢复全部固定支出提醒': 'All recurring alerts restored',
    '已勾选 FIRE 推演模式，点右下角保存生效': 'FIRE mode enabled — click Save to apply',
    '已更新分类': 'Category updated',
    '已保存备注': 'Note saved',
    '已保存月度预算上限': 'Monthly budgets saved',
    '已保存分类规则': 'Merchant rule saved',
    '已更新自转钱包关键词': 'Internal transfer keywords updated',
    '已删除该条规则': 'Rule deleted',
    '已撤销核对': 'Match undone',
    '已删除手动记录': 'Manual entry deleted',
    '已清空全部邮箱配置与本地暂存': 'All mail accounts & cache cleared',
    '已清空全部邮箱配置': 'All mail accounts cleared',
    '已找回旧忽略邮件': 'Legacy ignored emails recovered',
    '全部邮箱同步完成': 'All mail accounts synced',
    '已恢复到待处理账单': 'Restored to pending bills',
    '已记入': 'Saved to',
    '，已记住该发件人密码': ', sender password saved',
    '已导出本地备份 ZIP': 'Local backup ZIP exported',
    '已导出本地备份 ZIP（已排除授权码与账单密码）': 'Backup ZIP exported (tokens & passwords excluded)',
    '已保存本地备份（已排除授权码与账单密码）：': 'Backup saved (tokens & passwords excluded):',
    '已通过浏览器下载（请到默认「下载」文件夹查看）：': 'Downloaded via browser (check Downloads folder):',
    '打开所在文件夹': 'Open Folder',
    '恢复本地备份': 'Restore Local Backup',
    '校验通过，正在重启并应用': 'Verified — restarting to apply update',
    '点击「立即更新并重启」将下载安装包、校验 SHA256 并原地升级（保留全部个人数据）。':
      'Click "Update & Restart" to download, verify SHA256, and upgrade in place (all data kept).',
    '当前为源码模式，请使用 git pull 更新。': 'Source mode detected — run git pull to update.',
    '无更新说明': 'No release notes',
    '尚未配置更新仓库地址': 'Update repository URL not configured',
    '暂无已发布版本': 'No published releases yet',
    '当前已是最新版本': 'Already on the latest version',
    '下载并校验中…': 'Downloading & verifying…',
    '准备更新…': 'Preparing update…',
    '取消更新': 'Cancel Update',
    '正在取消…': 'Canceling…',
    '正在取消更新…': 'Canceling update…',
    '已取消更新': 'Update canceled',
    '重试更新': 'Retry Update',
    '正在获取版本与校验信息…': 'Fetching release & checksum…',
    '正在下载安装包…': 'Downloading installer…',
    '正在校验安装包完整性 (SHA256)…': 'Verifying package integrity (SHA256)…',
    '正在解压更新包…': 'Extracting update package…',
    '更新已就绪，正在自动重启应用…': 'Ready — restarting to apply update…',
    '更新已就绪，正在自动重启并应用': 'Ready — restarting to apply',
    '校验通过后自动安装': 'Installs automatically after verification',
    '请稍候，无需任何操作': 'Please wait — no action needed',
    '后台下载中': 'Downloading in background',
    '• 按文件覆盖投资配置、分类规则与备份内包含的月份账单': '• Overwrites invest config, rules, and included monthly bills',
    '• 若备份包含账单数据，本机多余的旧月份账单会被移出以保持精确一致': '• Removes local months absent from the backup when bills are included',
    '• 覆盖前会自动备份现有文件到 %LOCALAPPDATA%\\FinanceModel\\backups': '• Backs up current files to %LOCALAPPDATA%\\FinanceModel\\backups first',
    '手动录入': 'Manual',
    '未修改任何汇率': 'No exchange rate changes',
    '• 本机邮箱授权码与账单密码会完整保留（新机无邮箱配置时自动还原账号外壳）': '• Keeps local mail tokens & bill passwords (restores shells on new PCs)',
    '• 将移除该批次导入的流水，并解除被引用银行流水的核对标记': '• Removes transactions from this batch and unmatches bank rows',
    '• 不会影响其他批次或手动记账记录': '• Does not affect other batches or manual entries',

    // Global App Settings modal
    '应用设置': 'App Settings',
    '启用投资模块': 'Enable Investment Module',
    '关闭后隐藏左侧「投资」入口，已有持仓数据不会删除。': 'Hides the Invest tab in the sidebar. Your holdings stay intact.',
    '默认首页顺序': 'Default Home Order',
    '与左侧栏拖拽排序保持同步': 'Synced with sidebar drag order',
    '投资优先': 'Invest First',
    '记账优先': 'Ledger First',
    '外观主题': 'Theme',
    '跟随系统或固定浅色/深色': 'Follow system or lock light/dark',
    '界面语言': 'Language',
    '切换界面显示语言（中文 / English）': 'Switch UI language (Chinese / English)',
    '主显示币种': 'Display Currency',
    '切换后自动按汇率折算外币持仓与账单': 'Auto-converts foreign holdings & bills via FX rates',
    '汇率设置': 'Exchange Rates',
    '点击查看 / 自定义汇率': 'View or override FX rates',
    '正在加载汇率…': 'Loading rates…',
    '刷新汇率': 'Refresh Rates',
    '恢复自动': 'Reset Auto',
    '保存汇率': 'Save Rates',
    '问题反馈与交流群': 'Feedback & Support',
    '前往投资页配置持仓': 'Go to Invest Setup',
    '复制群号': 'Copy QQ ID',
    'Prisvest QQ 交流群二维码': 'Prisvest QQ Group QR',
    'QQ 群：1137523521': 'QQ Group: 1137523521',
    '请勿在群内发送真实账单原件或个人金额截图。': 'Do not share raw statements or personal amounts in the group.',
    '已复制 QQ 群号 1137523521': 'Copied QQ group ID 1137523521',
    '请手动复制群号：1137523521': 'Copy QQ group ID manually: 1137523521',

    // Welcome page & wizard
    '本地优先，账单与持仓仅保存在本机，不上传任何云端服务器。': 'Local-first. Your bills and holdings stay on this device — zero cloud uploads.',
    '初始化配置向导': 'Start Setup Wizard',
    '从备份 ZIP 恢复': 'Restore from Backup ZIP',
    '跳过配置，直接进入': 'Skip & Start Blank',
    '返回欢迎页': 'Back to Welcome',
    '配置步骤': 'Setup steps',
    '上一步': 'Back',
    '跳过此步': 'Skip',
    '下一步': 'Next',
    '完成并进入 Prisvest': 'Finish & Enter Prisvest',
    '跳过并进入': 'Skip & Enter',
    '个人基础配置': 'Basic Setup',
    '选择使用场景与外观偏好，后续随时可在「设置」中调整。': 'Choose your workflow and preferences. You can change them anytime in Settings.',
    '使用场景': 'Workflow',
    '仅记账（不投资）': 'Ledger Only',
    '聚焦账单导入、分类与收支分析，隐藏投资入口，共 2 步完成。': 'Focus on bill imports, categories, and cash flow. Hides Invest tab (2 steps).',
    '记账 + 投资理财': 'Ledger + Investing',
    '同时追踪持仓、资产配比、定投与收支，共 4 步完成。': 'Track holdings, target allocation, DCA, and cash flow (4 steps).',
    '外观主题与主币种': 'Theme & Base Currency',
    '默认首页': 'Default Home',
    '基础资金': 'Starting Cash & Debt',
    '可选，留空默认 0': 'Optional, defaults to 0',
    '当前现金 / 应急金（': 'Cash / Emergency Fund (',
    '当前负债（': 'Debt (',
    '记账配置': 'Ledger Setup',
    '全部选项均可跳过，进入记账页后也能随时导入或调整规则。': 'Everything here is optional — you can import bills or edit rules later.',
    '月度核心消费预警线（': 'Monthly Core Spending Alert (',
    '月度核心消费预警线（元/月，0 关闭）': 'Monthly Core Spending Alert (0 = off)',
    '自定义内部划转 / 攒钱账户关键词': 'Internal Transfer / Savings Keywords',
    '逗号分隔': 'comma-separated',
    '如：小荷包, 零钱通, 活期宝': 'e.g. Vault, Savings Pocket, Reserve',
    '导入首批账单': 'Import Initial Bills',
    '可选，支持 CSV / XLSX / PDF / 加密 ZIP': 'Optional: CSV / XLSX / PDF / encrypted ZIP',
    '点击选择或拖拽账单文件到此': 'Click or drop bill files here',
    '支持微信、支付宝、银行卡账单及加密压缩包': 'Supports WeChat Pay, Alipay, bank statements & encrypted ZIPs',
    '选择或拖拽账单文件导入': 'Click or drop bill files to import',
    '投资目标与当前持仓': 'Goals & Current Holdings',
    '目标模式与持仓明细均可留空跳过，随时可在投资页维护。': 'Optional — skip now and manage holdings anytime on the Invest page.',
    '目标模式': 'Goal Mode',
    '关闭目标（极简）': 'No Goal (Minimal)',
    '关闭（极简）': 'None (Minimal)',
    '纯资产与收支追踪': 'Pure net worth & spending tracking',
    '自定义目标': 'Custom Goal',
    '如首付、备用金目标': 'Down payment, reserve fund, etc.',
    '攒首付 / 存 50 万等': 'Down payment, reserve fund, etc.',
    'FIRE 自由': 'FIRE Goal',
    '提领率与退休推演': 'Withdrawal rate & retirement projection',
    '目标名称': 'Goal Name',
    '目标金额（': 'Target Amount (',
    '目标金额 (': 'Target Amount (',
    '目标金额（元）': 'Target Amount',
    '如：买房首付 / 储蓄目标': 'e.g. House Down Payment / Savings Goal',
    '例如：买房首付 / 备用目标': 'e.g. House Down Payment / Reserve',
    '当前年龄': 'Current Age',
    '年税后收入（': 'Annual After-Tax Income (',
    '年税后收入 (': 'Annual After-Tax Income (',
    '年税后收入（元）': 'Annual After-Tax Income',
    '年生活支出（': 'Annual Living Expenses (',
    '年生活支出 (': 'Annual Living Expenses (',
    '年生活支出（元）': 'Annual Living Expenses',
    '持仓明细': 'Holdings',
    '填 6 位代码可自动补全名称与类别': 'Enter fund code or ticker (e.g. VOO, 2800.HK) to auto-fill',
    '+ 添加持仓': '+ Add Holding',
    '代码/Ticker': 'Code / Ticker',
    '名称': 'Name',
    '类别': 'Category',
    '币种': 'Currency',
    '当前金额(': 'Value (',
    '原始成本(': 'Cost Basis (',
    '月定投(': 'Monthly DCA (',
    '申购费率(%)': 'Fee (%)',
    '基金/资产名称': 'Fund / Asset name',
    '同当前': 'Same as value',
    '目标配比与汇总确认': 'Allocation & Summary',
    '核对初始配置；若跳过配比，将使用默认 60/20/10/10/0。': 'Review your setup. Skipping allocation uses default 60/20/10/10/0.',
    '5 类目标配比': 'Target Allocation (5 Classes)',
    '恢复默认 60/20/10/10': 'Reset 60/20/10/10',
    '权益 (%)': 'Equity (%)',
    '债券 (%)': 'Bond (%)',
    '黄金 (%)': 'Gold (%)',
    '现金 (%)': 'Cash (%)',
    '其他 (%)': 'Other (%)',
    '每月定投日（1–28）': 'Monthly DCA Day (1–28)',
    '暂未添加持仓，可跳过或点击「+ 添加持仓」': 'No holdings yet — skip or click "+ Add Holding"',
    '暂无持仓，点击右上角「+ 添加持仓」或直接跳过此步。': 'No holdings yet — click "+ Add Holding" or skip this step.',
    '跳过后将创建干净的空白初始档（不含任何演示假持仓），立即进入主界面。': 'Creates a clean empty workspace with no demo holdings.',
    '确定跳过配置并直接进入？': 'Skip Setup & Start Blank?',
    '已恢复备份，正在进入…': 'Backup restored, entering…',
    '初始化完成，正在进入…': 'Setup complete, entering…',
    '基础配置': 'Basic Setup',
    '目标与持仓': 'Goals & Holdings',
    '配比确认': 'Allocation',
    '使用模式': 'Mode',
    '仅记账': 'Ledger Only',
    '基础现金': 'Starting Cash',
    '初始现金 / 应急金': 'Starting Cash / Emergency',
    '当前负债': 'Debt',
    '负债': 'Debt',
    '持仓数量': 'Holdings',
    '月定投合计': 'Monthly DCA',
    '关闭目标': 'No Goal',
    '从备份恢复': 'Restore Backup',
    '导入结果：': 'Import result: ',
    '密码错误，请重试': 'Wrong password, retry',
    '密码错误，请重新输入': 'Wrong password, try again',
    '需解密': 'Locked',
    '加密文件': 'Encrypted file',
    '各类别目标配比之和必须为 100%': 'Target allocation must sum to 100%',
    '各类别目标占比之和必须为 100%': 'Target allocation must sum to 100%',
    '已导入账单数据，完成向导后将自动同步至记账与投资收支。': 'Bills imported — cash flow syncs automatically after setup.',

    // Welcome & dashboard data-tips
    '活期存款、余额宝、货币基金等随时可取的备用资金；计入净资产，但不计入投资仓/FIRE 基数。留空默认 0。':
      'Liquid cash, savings, or money-market funds. Counts toward net worth, not invested portfolio/FI base. Defaults to 0.',
    '活期存款、余额宝、货币基金等随时可取的备用资金；计入净资产，但不计入投资仓/FIRE 基数。':
      'Liquid cash, savings, or money-market funds. Counts toward net worth, not invested portfolio/FI base.',
    '信用卡未还账单、消费贷等需要偿还的负债；净资产 = 全部资产 − 负债。留空默认 0。':
      'Credit card balances, loans, or other debt. Net worth = total assets − debt. Defaults to 0.',
    '剔除偶发大额后的日常开支警戒线；单月超出该金额时记账页会标黄提醒。填 0 表示关闭预警。':
      'Monthly core-spending warning threshold (excludes rare large items). Set 0 to disable.',
    '剔除偶发大额后的日常开支警戒线；单月超出时记账页标黄提醒。填 0 关闭预警。':
      'Monthly core-spending warning threshold. Highlights month in yellow when exceeded; 0 disables.',
    '商家名包含这些关键词的非收益流水会自动归为「内部划转」，不计入消费（如小荷包、零钱通、存钱罐等），多个用逗号分隔。':
      'Non-income rows matching these merchant keywords are auto-tagged as Internal Transfer (comma-separated).',
    '填 6 位国内基金代码或美/港股 ETF 代码（如 000311、VOO、2800.HK）可自动识别名称、类别与币种；非行情资产可留空。':
      'Enter a 6-digit CN fund code or global ticker (e.g. 000311, VOO, 2800.HK) to auto-fill name, class & currency.',
    '填 6 位国内基金代码或美/港股 ETF 代码（如 000311、VOO、2800.HK）可自动识别名称、类别与币种，并自动拉取净值/收盘价；非行情资产可留空。':
      'Enter a 6-digit CN fund code or global ticker (e.g. 000311, VOO, 2800.HK) to auto-fill and fetch live quotes.',
    '支持 6 位国内基金代码或美/港股/ETF 代码（如 050025、VOO、2800.HK），输入后自动识别名称、类别与币种。':
      'Supports 6-digit CN fund codes and global stocks/ETFs (e.g. 050025, VOO, 2800.HK) with auto-fill.',
    '该资产当前的最新总市值，用于计算净资产、持仓占比与资产配比偏离。':
      'Current market value, used for net worth, weights, and allocation drift.',
    '该资产当前的最新总市值（按所选币种填写），用于计算净资产、持仓占比与资产配比偏离。':
      'Current market value (in selected currency), used for net worth and allocation drift.',
    '累计投入该资产的真实本金，用于计算持有收益与收益率；不填则默认等于当前金额（持有收益从 0 起算）。':
      'Total principal invested, used for P&L and return %. Blank defaults to current value (0 P&L).',
    '累计投入该基金的真实本金（含在途申购金额，按所选币种填写），用于计算持有收益与收益率。':
      'Total principal invested (incl. pending buys, in selected currency), used for P&L and return %.',
    '计划每月自动投入该标的的金额；每月定投日后刷新行情时按计划记入份额，填 0 表示不定投。':
      'Planned monthly auto-invest amount. Applied after the DCA day when refreshing quotes; 0 disables.',
    '填 0 表示不加入每月自动定投计划。': 'Enter 0 to exclude from monthly auto-DCA.',
    '输入 6 位代码自动带出主流平台 1 折申购费率（C 类为 0%），可按实际购买渠道手改；留空默认 0.10%。':
      'Auto-fills typical discounted fee for CN funds (0% for Class C). Editable; blank defaults to 0.10%.',
    '输入 6 位代码自动带出主流平台 1 折费率，可按实际购买渠道手改；用于定投及在途确认折算份额。':
      'Auto-fills typical discounted fee for CN funds. Editable; used when converting DCA/pending buys to shares.',
    '设定权益、债券、黄金、现金、其他五类资产的理想占比（合计须为 100%），用于判断超配/低配并给出再平衡提示。':
      'Target weights across 5 asset classes (must sum to 100%), used for rebalance alerts.',
    '每月执行定投扣款的日期（1–28 日）；遇周末或节假日会自动顺延至下一交易日按确认净值记账。':
      'Monthly DCA day (1–28). Weekends/holidays roll forward to the next trading day.',
    '每月执行定投扣款的日期；遇周末或节假日自动顺延至下一交易日按确认净值记账。':
      'Monthly DCA day. Weekends/holidays roll forward to the next trading day.',
    '某类资产实际占比偏离目标占比超过该百分点时提示再平衡（如 ±5pp）；填 0 关闭提示。':
      'Triggers rebalance hint when any class drifts beyond ±pp from target; 0 disables.',
    '收到年终奖或额外收入时，默认建议投入投资仓的比例（其余留作消费或现金），可在「奖金拆分」实时调整。':
      'Default share of bonuses/extra income suggested for investing (adjustable in Bonus Split).',
    '场外 QDII 联接基金单日限购额度达到或高于该金额时，雷达提示「放宽限购」。':
      'Signals "limit relaxed" when a China QDII feeder fund allows at least this daily quota.',
    '场内 ETF 市价相对最近参考净值的溢价率低于或等于该阈值时，雷达提示关注买入窗口。':
      'Signals a buy window when an onshore China ETF premium vs reference NAV is at or below this threshold.',
    '记账满 6 个月后将自动改用实际年化值，未满时按此预算基线估算年储蓄。':
      'Replaced automatically once 6+ months of ledger bills are imported.',
    '决定财务自由目标金额的基数（年支出 ÷ 安全提领率）；记账满 6 个月后自动用实际年化值。':
      'Base for FI target (annual spend ÷ withdrawal rate). Auto-replaced after 6+ months of bills.',
    '真实购买力口径下的年化收益 = 名义收益 − 通胀，如 6% − 2.5% ≈ 3.5%。':
      'Inflation-adjusted annual return (nominal − inflation, e.g. 6% − 2.5% ≈ 3.5%).',
    '仅用于把今日购买力目标换算为未来名义金额参考。':
      "Used only to convert today's-value FI target to a nominal future reference.",
    '叠加到每年刚性支出中，提高财务自由安全垫。':
      'Added to annual baseline spending for extra FI safety margin.',
    '每年从投资组合提取的比例，3.5% 约等于 28.6 倍年支出。':
      'Annual withdrawal rate from portfolio (3.5% ≈ 28.6× annual spending).',
    '正常年份允许的动态消费上限比例。': 'Upper withdrawal rate allowed in normal/good market years.',
    '市场大幅下跌年份愿意临时压缩开支的比例，可显著提高组合存活率。':
      'Temporary spending cut during major drawdowns to boost portfolio survival.',
    '到达该年龄后，FI 后提款轨迹切换为「后期提款率」。':
      'Age when post-FI trajectory switches to the late-stage withdrawal rate.',
    '高龄阶段可适当提高消费或照护支出比例。': 'Higher spending/care withdrawal rate for later years.',
    '保证资产推演支撑到的目标年龄。': 'Target age through which projections must last.',
    '可选，选择后可按对应指数涨跌提供盘中参考估值。':
      'Optional index used for live intraday reference estimates.',
    '已确认到账的基金份额；新买尚未确认请填 0。':
      'Confirmed settled shares. Enter 0 for pending new purchases.',
    '已扣款但尚未确认份额的申购金额；到确认日刷新行情后会自动按确认净值折算份额并清零在途。':
      'Pending purchase amount not yet converted to shares; clears automatically on settlement.',

    // Dashboard overview & cards
    '投资总览': 'Portfolio Overview',
    '投资设置': 'Investment Settings',
    '投资设置导航': 'Investment settings navigation',
    '校准 / 记一笔': 'Reconcile / Trade',
    '表格': 'Table',
    '全部': 'All',
    '总览与行动': 'Overview',
    '收支与现金流': 'Cash Flow',
    '长期推演': 'Long-Term',
    '资产总览': 'Net Worth',
    '净资产 = 全部资产 − 负债': 'Net worth = Total assets − Debt',
    'FI 基数=投资仓（不含现金/应急金）': 'FI Base = Invested Portfolio (excl. cash)',
    '净资产': 'Net Worth',
    'FI 基数': 'FI Base',
    '净应急金': 'Net Cash',
    '应急金': 'Cash',
    '投资仓': 'Invested',
    '现金/货币基金 应急金': 'Cash / Emergency Fund',
    '现金/货币基金': 'Cash / Money Market',
    '现金/余额宝': 'Cash / Wallet',
    '现金/应急金': 'Cash / Emergency',
    '阶段一': 'Stage 1',
    '阶段二': 'Stage 2',
    '主目标': 'Main Goal',
    '阶段一 · 25×年储蓄': 'Stage 1 · 25× Annual Savings',
    '点击修改应急金': 'Click to edit emergency cash',
    '点击修改负债': 'Click to edit debt',
    '持仓行情': 'Holdings & Quotes',
    '新增基金': 'Add Holding',
    '刷新行情': 'Refresh Quotes',
    '更新中…': 'Updating…',
    '自动更新中…': 'Syncing…',
    '已更新': 'Updated',
    '刷新失败': 'Failed',
    '指数': 'Index',
    '我的市值': 'Value',
    '估值': 'Val.',
    '历史分位': 'Pct.',
    '昨日收益': 'Day P&L',
    '持有收益': 'Total P&L',
    '实时': 'Live',
    '离线 · 显示静态值': 'Offline · Cached',
    '本月行动': 'Monthly Action',
    'QDII 雷达': 'QDII Radar',
    '自选开启 QDII 限购与溢价雷达': 'Toggle optional China QDII quota & ETF premium radars',
    '自选开启海外 QDII 限购与溢价雷达': 'Toggle optional China QDII quota & ETF premium radars',
    '配置偏离': 'Allocation Drift',
    '权益占比': 'Equity Share',
    '仅供参考': 'Ref only',
    '✓ 均衡': '✓ Balanced',
    '✓ 已达标': '✓ On target',
    '待配置': 'Unset',
    '前往记账 →': 'Open Ledger →',
    '去校准 →': 'Reconcile →',
    '初始化持仓 →': 'Add Holdings →',
    '忽略本月': 'Dismiss',
    '关闭本月对账提醒，下个新账单月若再有偏差仍会提示': 'Dismiss for this month; future months with variance will still alert',
    '尚未配置持仓，添加持仓后将按目标配比给出操作建议': 'No holdings yet — add holdings to see rebalance actions',
    '尚未录入持仓，可随时配置你的真实持仓与定投计划': 'No holdings yet — configure your holdings & DCA anytime',
    '当前仍为示例持仓，请配置你的真实持仓与定投计划': 'Demo holdings active — replace with your real holdings & DCA',
    '暂无场外数据（点刷新行情拉取）': 'No CN QDII quota data yet (click Refresh Quotes)',
    '暂无场内数据（点刷新行情拉取）': 'No onshore ETF data yet (click Refresh Quotes)',
    '6 只场外 QDII 限额 + 4 只场内 ETF 溢价': '6 CN QDII quotas + 4 onshore ETF premiums',
    '2 只场外 QDII 限额 + 4 只场内 ETF 溢价': '2 CN QDII quotas + 4 onshore ETF premiums',
    '2 只场内 ETF 溢价': '2 onshore ETF premiums',
    '资产走势与实盘收益': 'Net Worth & Returns',
    '累计投入本金': 'Total Cost',
    '当前投资市值': 'Invested Value',
    '累计持有盈亏': 'Total P&L',
    '实盘年化 XIRR（估算）': 'Est. Annualized XIRR',
    '积累中': 'Building…',
    '暂无月度快照': 'No monthly snapshots',
    '累计本金': 'Total Cost',
    '现金流': 'Cash Flow',
    '预算基线 · 年度': 'Budget Baseline · Annual',
    '初始化填写': 'Initial Setup',
    '年收入（到手）': 'Annual Income',
    '年收入（实记）': 'Actual Income',
    '年个人消费': 'Annual Spend',
    '年储蓄': 'Annual Savings',
    '储蓄率': 'Savings Rate',
    '占收入': 'of income',
    '储蓄': 'Savings',
    '支出构成': 'Spending Breakdown',
    '年度口径': 'Annual',
    '年度口径 · 收入 → 消费/储蓄 → 去向': 'Annual · Income → Spend/Save → Flow',
    '年度预算口径 · 收入 → 消费/储蓄 → 去向': 'Annual Budget · Income → Spend/Save → Flow',
    '资金流向': 'Money Flow',
    '资金流向桑基图': 'Money flow Sankey diagram',
    '记账实际': 'Actual',
    '预算计划': 'Budget',
    '报销与回款': 'Reimb. & Offsets',
    '个人收入': 'Personal Income',
    '年收入': 'Annual Income',
    '账面支出': 'Gross Spending',
    '净结余': 'Net Savings',
    '投资净买入': 'Net Investments',
    '现金留存': 'Cash Retained',
    '储蓄留存': 'Savings Retained',
    '动用存量': 'From Reserves',
    '差额': 'Deficit',
    '权益定投': 'Equity DCA',
    '债券定投': 'Bond DCA',
    '个人收入 → 个人净消费': 'Personal Income → Net Spend',
    '个人代付/AA 回款，与账面支出对冲': 'Split/repayment offsets against gross spend',
    '公司报销入账，与账面差旅垫付对冲': 'Company reimbursement offset against gross spend',
    '长跑徽章': 'Milestones',
    '按当前数据实时点亮': 'Live progress from your data',
    '应急金 ≥2 个月（扣负债）': 'Emergency ≥2 mo',
    '储蓄率 ≥40%': 'Savings ≥40%',
    '被动收益覆盖水电': 'Passive ≥ Utilities',
    '定投满 12 个月': '12 mo DCA',
    '资产增长曲线': 'Growth Projection',
    'FI 增长曲线': 'FI Projection',
    'FI 主目标': 'FI Target',
    '净资产随年龄增长曲线': 'Net worth projection by age',
    '基准曲线': 'Baseline',
    '历史抽样 P25–P75': 'Bootstrap P25–P75',
    '月储蓄': 'Monthly Savings',
    '实际年化': 'Real Return',
    'FI 后资产轨迹': 'Post-FI Trajectory',
    '今日购买力': "today's value",
    'FI 情景': 'FI Scenarios',
    '实际年化下到达目标的年龄': 'Projected age to reach FI',
    '储蓄 × 收益 敏感度（岁）': 'Savings × Return (Age)',
    '悬停看复利 · 点击联动曲线': 'Hover for compounding · click to apply',
    '月存\\年化': 'Save\\Return',
    '压力测试': 'Stress Test',
    '市场下跌时会怎样': 'Estimated drawdown impact',
    '浮亏': 'Est. Loss',
    '剩余可投资金': 'Remaining Portfolio',
    '回补到目标': 'Rebalance Buy',
    '无需回补': 'No buy needed',
    '假设权益下跌': 'If Equity Drops',
    '假设权益下跌幅度': 'Assumed equity drawdown',
    '投资纪律': 'Strategy & Rules',
    '目标': 'Goal',
    '配置': 'Allocation',
    '买入': 'Buy',
    '卖出': 'Sell',
    '再平衡': 'Rebalance',
    '备注': 'Notes',
    '预期': 'Expectations',
    '未设定财务目标（可在「投资设置」切换为自定义目标或 FIRE 模式）': 'No goal set (enable Custom or FIRE in Investment Settings)',
    '未设置目标配比': 'No target allocation set',
    '可在上方「投资纪律」文本框写下你的止盈/退出规则（默认不启用自动择时）': 'Add your exit/take-profit rules in the memo above (auto-timing off)',
    '已关闭偏离阈值提示': 'Rebalance drift alert disabled',
    '表格视图': 'Table View',
    '资产配置': 'Asset Allocation',
    '科目': 'Item',
    '占比': 'Share',
    '年金额': 'Annual',
    '年龄': 'Age',
    '可投资金': 'Portfolio',
    '当前金额': 'Value',
    '原始成本': 'Cost Basis',
    '月定投': 'Monthly DCA',

    // Dashboard footnotes & long descriptions
    '指数点位/涨跌幅：股票指数盘中实时，债券指数按最近交易日收盘（非标的现价，市值按最新净值/收盘价），PE 和分位每日更新。PE 分位越低越便宜，红利股息率分位越高越便宜（仅供参考）。':
      'Index quotes: equities update live intraday; bond indices use latest close (holdings use latest NAV/close price). PE and percentiles update daily — lower PE or higher dividend percentile means cheaper (ref only).',
    '指数点位/涨跌幅；股票指数实时，债券指数为最近交易日收盘': 'Live intraday for equities; latest close for bond indices',
    '每月自动追加净资产、FI 基数与投入本金快照；满 2 个月后自动绘出累计走势对比图。':
      'Records monthly net worth, FI base, and total cost snapshots; chart appears after 2 months.',
    '基于已导入的投资流水估算，不代表全账户实际年化收益；仅在现金流与当前持仓成本偏差 ≤25% 且跨度 ≥14 天时计算。':
      'Estimated from imported investment flows (computed when flow vs cost gap ≤25% and span ≥14 days).',
    '支出按年预算；定投按当前月计划 × 12；剩余为现金留存。': 'Annualized budget; DCA = monthly plan × 12; remainder kept as cash.',
    '被动收益按投资仓 × 设定提领率估算，不是实际分红；徽章随数据自动更新。': 'Passive income = invested portfolio × withdrawal rate (estimate, not actual dividends).',
    '损失按权益市值×跌幅估算；权益占比按债券不变计算；未计债券收益、定投与再平衡。': 'Loss = equity value × drop; assumes bonds flat and ignores ongoing DCA or rebalancing.',
    '尚未导入记账数据，导入满 6 个月账单后将自动统计年收支（当前使用预算基线）':
      'No ledger data yet — import 6+ months of bills to replace the budget baseline.',
    '尚未导入记账账单，满 6 个月后将自动按记账数据统计年收支（当前使用预算基线）。':
      'No ledger bills yet — import 6+ months to switch from budget baseline to actuals.',
    '暂无基金持仓，点击右上角「+ 新增基金」或「投资设置」开始记录。':
      'No holdings yet. Click "+ Add Holding" or "Investment Settings" to start.',
    '导出全应用本地数据（投资配置、持仓、分类规则与各月账单）为 ZIP；自动排除邮箱授权码与账单密码，恢复时保留本机凭据。':
      'Exports local config, holdings, rules, and bills to a ZIP. Mail tokens and bill passwords are excluded and preserved on restore.',
    '正在检查 GitHub Releases…': 'Checking GitHub Releases…',

    // Dashboard modals & settings
    '持仓与定投、目标模块、资产配置、QDII 雷达与推演参数': 'Holdings, DCA, modules, allocation, QDII radar & FIRE assumptions',
    '本地保存持仓、应急金与月度定投计划；行情仅拉取公开净值': 'Stored locally; only public tickers/codes are fetched for quotes',
    '选择财务目标模式，按需开启或隐藏首页功能卡片': 'Choose goal mode and toggle home cards on or off',
    '设置 5 类目标资产配比、定投预警与 QDII 限购/溢价雷达': 'Set 5-class target allocation, DCA alerts & QDII radars',
    '设置 5 类目标资产配比、定投预警与海外 QDII 限购/溢价雷达': 'Set 5-class target allocation, DCA alerts & QDII radars',
    '估算每年结余、财务自由目标与预计达标年龄': 'Estimate annual savings, FI target & projected age',
    '记录个人配置、定投与再平衡原则，展示在首页纪律卡片中': 'Record allocation, DCA & rebalance rules shown on home',
    '极简资产与记账看板': 'Minimal net worth & ledger',
    '定投与待办提示卡片': 'DCA & to-do action card',
    '按 5 类目标提示超配/低配': 'Drift hints across 5 classes',
    '沪深300 PE / 红利股息分位': 'CSI 300 PE / Div. percentile',
    '储蓄×年化预测与滑块试算': 'Savings × return interactive chart',
    '达标后固定/后期提款对比': 'Fixed vs late-stage drawdowns',
    '储蓄×收益率敏感度': 'Savings × return matrix',
    '权益下跌冲击估算': 'Equity drawdown impact',
    '资产里程碑成就墙': 'Milestone badges',
    '个人策略备忘与规则': 'Strategy memo & rules',
    '投资 → 记账，启动打开投资': 'Invest → Ledger (opens Invest)',
    '记账 → 投资，启动打开记账': 'Ledger → Invest (opens Ledger)',
    '每月定投日 (1–28)': 'Monthly DCA Day (1–28)',
    '再平衡偏离阈值 (pp)': 'Rebalance Drift Band (pp)',
    '奖金追加投资比例 (%)': 'Bonus Invest Share (%)',
    '记账核心消费预警线 (': 'Core Spend Alert (',
    '按需勾选你要盯的海外指数（默认全部关闭，关闭项不发网络请求）。': 'Toggle overseas indices to monitor (all off by default; zero requests when off).',
    '按需勾选要盯的 QDII 标的（默认全部关闭，关闭项不发网络请求）。': 'Toggle QDII trackers to monitor (all off by default; zero requests when off).',
    '场外日限额阈值 (元/天)': 'CN QDII Daily Quota (CNY/day)',
    '场内溢价阈值 (%)': 'Onshore ETF Premium (%)',
    '当前未开启「FIRE 自由」目标或资产增长曲线，下方参数仅作预留。': 'FIRE goal or growth chart is currently off; values below are kept for later.',
    '开启自由测算': 'Enable FIRE Mode',
    '预期扣通胀年化 (%)': 'Real Annual Return (%)',
    '预期通胀率 (%)': 'Inflation Rate (%)',
    '额外年医疗预留 (': 'Extra Medical / yr (',
    '安全提领率 (%)': 'Safe Withdrawal Rate (%)',
    '弹性提领率 (%)': 'Dynamic Withdrawal Rate (%)',
    '熊市支出削减 (%)': 'Bear-Market Spend Cut (%)',
    '高龄切换年龄': 'Late-Stage Switch Age',
    '后期提款率 (%)': 'Late Withdrawal Rate (%)',
    '测算终了年龄': 'Projection End Age',
    '保存后显示在「投资纪律」卡片中，仅保存在本机': 'Shown in Strategy & Rules card; stored locally only',
    '写下你的配置比例、定投节奏、再平衡与卖出规则……': 'Write your allocation, DCA, rebalance & exit rules…',
    '数据备份与恢复': 'Backup & Restore',
    '导出备份 ZIP': 'Export Backup ZIP',
    '从 ZIP 恢复': 'Restore from ZIP',
    '重新检查': 'Check Again',
    '前往 Release': 'Open Releases',
    '立即更新并重启': 'Update & Restart',
    '暂不更新': 'Later',
    '记申购/赎回': 'Buy / Sell',
    '核对份额': 'Reconcile Shares',
    '奖金拆分': 'Bonus Split',
    '去记申购': 'Go to Buy',
    '基金': 'Fund',
    '方向': 'Action',
    '买入 / 申购（按下一交易日净值/收盘价确认）': 'Buy (settles on next close / NAV)',
    '卖出 / 赎回（按最新净值/收盘价扣减份额）': 'Sell (deducts shares at latest price)',
    '申购（按 15:00 算 T+1 确认）': 'Buy (settles on next close / NAV)',
    '赎回（按最新净值扣减份额）': 'Sell (deducts shares at latest price)',
    '例如 1000': 'e.g. 1000',
    '下单时间（可选）': 'Order Time (optional)',
    '实际份额': 'Actual Shares',
    '持仓与定投（可选）': 'Holdings & DCA (optional)',
    '无（按净值日更新）': 'None (use NAV date)',
    '沪深300 (sh000300)': 'CSI 300 (sh000300)',
    '中证红利 (sh000922)': 'CSI Dividend (sh000922)',
    '中证500 (sh000905)': 'CSI 500 (sh000905)',
    '上证50 (sh000016)': 'SSE 50 (sh000016)',
    '标普500 (usINX)': 'S&P 500 (usINX)',
    '纳斯达克 (usIXIC)': 'Nasdaq (usIXIC)',
    '恒生指数 (hkHSI)': 'Hang Seng (hkHSI)',
    '中证全债 (H11001)': 'CSI Bond (H11001)',
    '自动识别，可修改': 'Auto-filled, editable',
    '输代码自动匹配，可改': 'Code auto-fills, editable',
    '额外收入 / 奖金（': 'Extra Income / Bonus (',
    '追加投资比例': 'Invest Share',
    '请先添加基金持仓': 'Add a fund holding first',
    '请至少保留一项有效持仓': 'Keep at least one valid holding',
    '终了年龄必须大于切换年龄': 'End age must exceed switch age',
    '终了年龄必须大于当前年龄': 'End age must exceed current age',
    '切换年龄不能小于当前年龄': 'Switch age cannot be below current age',
    '【配置目标】权益 60% / 债券 20% / 黄金 10% / 现金 10%': '[Allocation] Equity 60% / Bond 20% / Gold 10% / Cash 10%',
    '【定投节奏】发薪后固定日执行，不预测短期涨跌': '[DCA] Invest on fixed payday without timing the market',
    '【再平衡】单类别偏离目标超过 ±5pp 时优先用新增资金回补': '[Rebalance] Direct new cash when drift exceeds ±5pp',
    '【退出规则】达到个人财务目标或资金用途临近时逐步降波动': '[Exit] Gradually lower risk near goal or liquidity need',
    '持仓与定投': 'Holdings & DCA',
    '目标与模块': 'Goals & Modules',
    '配置与雷达': 'Allocation & Radar',
    '自由测算': 'FIRE Calculator',
    '应急金 / 现金 (': 'Emergency Cash (',
    '+ 添加资产': '+ Add Asset',
    '可自由增删，不限标的': 'Add or remove holdings freely',
    '目标配比在「配置与雷达」修改，当前年龄在「自由测算」修改。': 'Edit target allocation in Allocation & Radar, age in FIRE Calculator.',
    '功能模块（按需开启）': 'Modules (Toggle as needed)',
    '极简推荐': 'Minimal',
    '全开 FIRE': 'Full FIRE',
    '配比偏离提示': 'Rebalance Alerts',
    '大盘估值参考': 'Market Valuation',
    'FI 后提款轨迹': 'Post-FI Trajectory',
    '达标情景矩阵': 'FI Scenarios Matrix',
    '目标资产配置（合计须为 100%）': 'Target Allocation (must total 100%)',
    '侧边栏顺序与默认首页': 'Sidebar Order & Default Home',
    'QDII 限购 / 溢价雷达': 'China QDII Quota & ETF Premium Radar',
    '定投、再平衡与预警': 'DCA, Rebalance & Alerts',
    '基础假设': 'Core Assumptions',
    '高级退休与提领参数': 'Advanced Retirement & Withdrawal',
    '默认已配稳健值，一般无需修改': 'Conservative defaults — usually no change needed',
    '我的投资纪律 / 备忘（留空则显示自动摘要）': 'My Investment Rules / Memo (blank = auto summary)',
    '填入参考模板': 'Use Template',
    '状态与快捷键': 'Status & Shortcuts',
    '记账明细': 'Ledger',
    '深浅色切换': 'Toggle Theme',
    '隐私模糊模式': 'Privacy Blur',
    '聚焦搜索框': 'Focus Search',
    '关闭弹窗/抽屉': 'Close Modal / Drawer',
    '本面板': 'This Panel',
    '代码 / Ticker': 'Code / Ticker',
    '基金名称': 'Name',
    '资产类别': 'Asset Class',
    '跟踪指数': 'Benchmark Index',
    '资产币种': 'Currency',
    '已确认份额': 'Confirmed Shares',
    '持仓成本': 'Cost Basis',
    '在途申购': 'Pending Buy',
    '月定投金额': 'Monthly DCA',
    '申购费率 (%)': 'Purchase Fee (%)',
    '国内权益': 'Domestic Equity',
    '海外权益（QDII）': 'Global Equity / QDII',
    '预计年结余': 'Est. Annual Savings',
    '财务自由目标': 'FI Target',
    '预计达标年龄': 'Est. FI Age',
    '收入 − 支出': 'Income − Spend',
    '个人留存 / 消费奖励': 'Personal Spend / Keep',
    '修改应急金': 'Edit Emergency Cash',
    '修改负债': 'Edit Debt',
    '开始配置': 'Get Started',
    '配置持仓与定投': 'Configure Holdings & DCA',
    '例如 050025 / VOO / 2800.HK': 'e.g. 050025 / VOO / 2800.HK',
    '去记账页补充': 'Go to Ledger',
    '查看记账': 'Open Ledger',
    '标普500': 'S&P 500',
    '纳指100': 'Nasdaq 100',
    '日经225': 'Nikkei 225',
    '德国DAX': 'DAX',
    '沪深300': 'CSI 300',
    '中证红利': 'CSI Dividend',
    '中证500': 'CSI 500',
    '上证50': 'SSE 50',
    '纳斯达克': 'Nasdaq',
    '恒生指数': 'Hang Seng',
    '中证全债': 'CSI Bond',
    '月存\\年化': 'Save\\Ret.',
    '暂无持仓基金，请先在持仓列表点击「+ 新增基金」或「投资设置」添加持仓。': 'No holdings yet — click "+ Add Holding" or "Investment Settings" to add one.',
    '当前为虚构演示数据，点击右侧自定义你的资产与持仓（不限标的）。': 'Demo data active — customize your real assets and holdings on the right.',
    '还没有持仓记录，随时录入现金、基金或定投计划开始资产追踪。': 'No holdings yet — add cash, funds, or DCA plans anytime to start tracking.',
    '恢复完成后将直接进入主界面。': 'Enters the app immediately after restore.',
    '以下压缩包或 PDF 受密码保护，请输入解压密码后重试：': 'These archives or PDFs are password-protected. Enter passwords to retry:',
    '解密并导入': 'Unlock & Import',
    '正在编辑邮箱：': 'Editing account: ',
    '忽略失败': 'Ignore failed',
    '忽略失败：': 'Ignore failed: ',

    // Books Ledger
    '单月': 'Month',
    '近3月': '3M',
    '近6月': '6M',
    '近12月': '12M',
    '自定义': 'Custom',
    '记账设置': 'Ledger Settings',
    '记账设置导航': 'Ledger settings navigation',
    '预算上限、消费分类、商家规则与内部划转': 'Budgets, categories, merchant rules & internal transfers',
    '记一笔': 'Add Entry',
    '导入账单': 'Import Bills',
    '还没有记账数据': 'No transactions yet',
    '首次使用建议先导入': 'Start by importing the ',
    '微信 / 支付宝 / 银行导出的加密压缩包或 PDF 密码通常在导出通知或短信中查看；密码仅用于本次解压，不会保存。':
      'Passwords for encrypted ZIP/PDF statements are sent in export notifications or SMS; used once and never saved.',
    '本机直连邮箱 IMAP，不经第三方服务器、不改未读状态；授权码由 Windows DPAPI 加密存本机。建议优先使用专门收账单的副邮箱。':
      'Connects directly via IMAP (read-only, no third-party servers). App passwords are encrypted locally with Windows DPAPI.',
    '本月收入': 'Income',
    '区间收入': 'Income',
    '本月支出': 'Expenses',
    '区间支出': 'Expenses',
    '本月账面支出': 'Gross Spending',
    '区间净消费': 'Net Spending',
    '本月结余': 'Net Balance',
    '区间结余': 'Net Balance',
    '日均支出': 'Daily Avg',
    '期间收入': 'Income',
    '期间支出': 'Expenses',
    '期间结余': 'Net Balance',
    '含报销入账后真实净结余': 'Net balance incl. reimbursements',
    '不含报销': 'excl. reimb.',
    '支出分类': 'Spending by Category',
    '支出分类横向条形图': 'Spending by category bar chart',
    '商家支出横向条形图': 'Top merchants bar chart',
    '每日支出折线图': 'Daily spending line chart',
    '近十二个月收入支出折线图': '12-month income & expense chart',
    '净额，退款已冲减 · 点分类筛选明细': 'Net of refunds · Click a bar to filter',
    '颜色越深表示当天支出越多；点某天可筛选明细，再点一次取消。': 'Darker = higher spend. Click a day to filter; click again to clear.',
    '支出（净）': 'Net Spend',
    '预算上限': 'Budgets',
    'Top 商家': 'Top Merchants',
    '按支出金额': 'By spending',
    '每日支出': 'Daily Spending',
    '当月': 'This month',
    '日历': 'Calendar',
    '折线': 'Line',
    '近 12 个月': 'Last 12 Months',
    '收入 / 支出': 'Income / Expenses',
    '收入': 'Income',
    '支出': 'Expenses',
    '数据表': 'Data Table',
    '不计入支出，单独列示': 'Tracked separately from spending',
    '本月买入': 'Buys',
    '区间买入': 'Buys',
    '赎回 / 卖出': 'Sells',
    '赎回/卖出': 'Sells',
    '收益 / 分红': 'Yield / Div',
    '收益/分红': 'Yield / Div',
    '余额转入': 'Transfers In',
    '产品 / 商家': 'Fund / Merchant',
    '明细': 'Details',
    '投资买卖、收益和余额转入均不计入上方支出/收入；「余额转入」是余额转余额宝等内部划转。':
      'Investment buys/sells, yields, and wallet transfers are tracked separately from spending and income.',
    '搜索商家 / 商品 / 备注': 'Search merchant / description / note',
    '搜索商家、商品或备注': 'Search merchant, description or note',
    '只看消费（含退款）': 'Spending only (incl. refunds)',
    '含收入': 'Incl. income',
    '全部（含投资/还款/内转）': 'All (incl. invest / repay / transfer)',
    '全部分类': 'All Categories',
    '全部平台': 'All Platforms',
    '时间：最新优先': 'Sort: Newest first',
    '金额：从高到低': 'Sort: Amount high → low',
    '金额：从低到高': 'Sort: Amount low → high',
    '显示银行已核对': 'Show bank-matched',
    '改分类时记住商家': 'Remember merchant rule',
    '同步本月同商家': 'Apply to same merchant',
    '撤销导入': 'Undo Import',
    '撤销最近一次导入的账单批次': 'Undo most recent import batch',
    '导出 CSV': 'Export CSV',
    '导出当前筛选明细为 CSV': 'Export filtered rows as CSV',
    '日期': 'Date',
    '分类': 'Category',
    '商家': 'Merchant',
    '商家 / 说明': 'Merchant / Note',
    '商品 / 说明': 'Description',
    '平台': 'Platform',
    '支付方式': 'Payment Method',
    '金额': 'Amount',
    '金额（': 'Amount (',
    '状态': 'Status',
    '没有匹配的流水。': 'No matching transactions.',
    '当前无明细可导出': 'No rows to export',
    '暂无数据': 'No data',
    '本月没有消费记录': 'No expenses this month',
    '点击添加备注': 'Add note',
    '点击编辑备注': 'Edit note',
    '输入备注，回车保存': 'Type note, Enter to save',
    '+ 备注': '+ Note',
    '已核对': 'Matched',
    '查看并分类': 'Review & Categorize',
    '去确认': 'Review',
    '账单覆盖': 'Bill Coverage',
    '3 渠道账单覆盖矩阵（近 12 月）': '3-Channel Coverage (Last 12 mo)',
    '固定支出': 'Recurring',
    '固定支出 / 订阅雷达': 'Recurring & Subscriptions',
    '暂未检测到稳定周期性支出': 'No recurring expenses detected yet',
    '银行卡入账类型确认': 'Confirm Bank Deposit Type',
    '银行转出未计入': 'Excluded Bank Transfers',
    '删除此条手动记录': 'Delete manual entry',
    '撤销自动核对（不再自动合并）': 'Undo auto-match (do not re-merge)',
    '确认这不是同一笔？撤销后将恢复计入支出，且后续不再自动核对。': 'Mark as separate? Restores this expense and prevents auto-matching.',
    '撤销核对': 'Undo Match',
    '确认删除这条手动录入的记录？': 'Delete this manual entry?',
    '删除记录': 'Delete Entry',
    '导入结果': 'Import Summary',
    '撤销本次导入': 'Undo This Import',
    '撤销导入批次': 'Undo Import Batch',
    '最近一次导入': 'Last import',
    '本次导入': 'This import',
    '请在桌面应用中导入账单': 'Import bills in the desktop app',
    '请拖入 CSV / XLSX / PDF / ZIP 格式账单文件': 'Drop CSV / XLSX / PDF / ZIP bill files',
    '重复交易按「交易单号 / 银行流水指纹」自动跳过；银行流水与微信、支付宝核对上的笔数标记为已核对，不重复计入。':
      'Duplicates are skipped automatically by transaction ID or bank fingerprint; matched bank rows are flagged without double-counting.',
    '输入账单解压密码': 'Enter File Password',
    '请输入解压密码': 'Enter file password',
    '请输入密码': 'Enter password',
    '请先输入密码': 'Enter password first',
    '已跳过（未输入密码）': 'Skipped (no password)',
    '跳过加密文件': 'Skip Encrypted Files',
    '确认解压并导入': 'Unlock & Import',
    '本地导入': 'Local Files',
    '邮箱拉取': 'Mail Sync',
    '邮箱配置': 'Mail Accounts',
    '选择本地账单文件': 'Choose Local Bill Files',
    '支持微信 / 支付宝 / 银行卡 CSV · XLSX · PDF · 加密 ZIP（可多选）': 'WeChat Pay / Alipay / bank CSV, XLSX, PDF & encrypted ZIP',
    '支持点击选择，或直接将微信 / 支付宝 / 银行卡账单（CSV / XLSX / PDF / 加密 ZIP）拖入页面导入，可一次多选。':
      'Click to pick or drag & drop WeChat Pay / Alipay / bank statements (CSV, XLSX, PDF, or encrypted ZIP).',
    '尚未同步': 'Not synced yet',
    '拉取邮箱账单': 'Sync Now',
    '拉取账单': 'Sync',
    '全部拉取': 'Sync All',
    '全部已绑定邮箱': 'All connected accounts',
    '已忽略': 'Ignored',
    '点此找回': 'Recover',
    '待补授权码': 'Needs app password',
    '请先补充该邮箱的授权码': 'Add an app password for this account first',
    '该邮箱待处理账单数': 'Pending bills for this account',
    '已记住的固定账单密码（本机 DPAPI 加密，拉取对应发件人加密账单时自动解密）':
      'Saved fixed bill passwords (DPAPI encrypted locally; auto-unlocked on sync)',
    '记住此发件人密码（适合银行固定密码，本机加密保存）':
      'Remember sender password (for fixed bank passwords, encrypted locally)',
    '解密入库': 'Unlock & Import',
    '取消编辑': 'Cancel Edit',
    '移除同步邮箱': 'Remove Mail Account',
    '确定清空全部已保存的邮箱配置、授权码和待处理暂存附件？': 'Clear all mail configs, app passwords, and staged attachments?',
    '未在邮箱中找到该邮件（可能已删除或超出回溯范围）': 'Email not found (may be deleted or outside lookback window)',
    '此邮件不含直接附件，请手动下载后导入': 'No direct attachment — download manually to import',
    '账单邮件': 'Bill email',
    '该平台': 'This provider',
    '已加密': 'Encrypted',
    '输入解压 / 打开密码': 'Enter archive / PDF password',
    '输入 QQ 号或邮箱前缀': 'Enter QQ number or email prefix',
    '输入邮箱前缀（无需填后缀）': 'Enter username (no domain suffix)',
    '例如 bills@example.com': 'e.g. bills@example.com',
    '粘贴 16 位授权码': 'Paste 16-char app password',
    '留空保持原授权码不变，如需更换请填写新授权码': 'Leave blank to keep existing app password',
    '邮箱服务商': 'Provider',
    'QQ 邮箱': 'QQ Mail',
    '网易 163 邮箱': '163 Mail',
    '网易 126 邮箱': '126 Mail',
    '自定义 IMAP': 'Custom IMAP',
    '回溯天数（1-365）': 'Lookback Days (1–365)',
    '邮箱地址': 'Email Address',
    'IMAP 授权码 / 应用专用密码（非登录密码）': 'IMAP App Password (not login password)',
    'IMAP 服务器': 'IMAP Server',
    'SSL 端口': 'SSL Port',
    '启动时静默检查新账单（有新邮件仅亮红点）': 'Check silently on startup',
    '清空全部邮箱': 'Clear All',
    '测试连接': 'Test Connection',
    '手动记一笔': 'Add Manual Entry',
    '补充现金、AA 等未走微信 / 支付宝 / 银行卡的日常收支。': 'Log cash, split bills, or other manual income/expenses.',
    '类型': 'Type',
    '商家 / 对方': 'Merchant / Payee',
    '交易币种': 'Currency',
    '例如 35.50': 'e.g. 35.50',
    '例如 便利店 / AA 聚餐': 'e.g. Groceries / Dinner split',
    '备注（可选）': 'Note (optional)',
    '消费分类': 'Categories',
    '商家规则': 'Merchant Rules',
    '内部划转': 'Internal Transfers',
    '暂未设置分类上限': 'No category caps set',
    '留空或填 0 表示不设上限；≥90% 标黄，超支标红': 'Leave blank or 0 for no cap; warns at ≥90%, alerts when over.',
    '新增或删除分类，手动记账、预算与明细下拉即时同步': 'Add or remove categories; syncs across forms, budgets & filters.',
    '按精确名称或关键词自动归类新导入账单': 'Auto-categorize newly imported bills by merchant match.',
    '匹配关键词的账户互转自动排除出日常消费': 'Transfers matching keywords are excluded from spending.',
    '一键添加常见消费分类，或自定义名称与自动匹配关键词；保存后手动记账、预算上限、明细改分类立即同步。':
      'Add preset or custom categories with optional keywords; syncs across the ledger immediately.',
    '精确匹配优先于包含关键词；导入新账单时会优先按这里匹配。':
      'Exact match takes priority over contains; applied to newly imported bills.',
    '同时刷新历史未手动改过的匹配流水': 'Also re-tag auto-classified history',
    '仅重算自动分类的历史记录；你在表格里手动改过分类的账单不会被覆盖。':
      'Only updates auto-classified rows; manual edits are never overwritten.',
    '商户名包含以下关键词的非收益流水会自动归为「内部划转」，不计入消费（如自定义攒钱账户或理财名）。':
      'Non-income rows matching these keywords are tagged as Internal Transfer and excluded from spend.',
    '同时将历史未手动改过的匹配流水转为内部划转': 'Also re-tag matching history as Internal Transfer',
    '内部划转（如余额宝、小荷包、信用卡还款、自转卡）只记录资金搬家，不计入消费和收入统计。':
      'Wallet moves, card repayments, and self-transfers are excluded from spending and income.',
    '暂无自定义关键词（系统已内置支付宝小荷包、余额宝、零钱通等）': 'No custom keywords (common wallet terms are built in)',
    '没有匹配的规则': 'No matching rules',
    '暂无已保存的商家分类规则': 'No saved merchant rules yet',
    '请输入分类名称': 'Enter a category name',
    '请输入商家名称或关键词': 'Enter a merchant name or keyword',
    '请输入自转钱包关键词': 'Enter an internal transfer keyword',
    '新分类名（如 咖啡茶饮）': 'New category (e.g. Coffee)',
    '自动匹配关键词，逗号分隔（选填）': 'Auto-match keywords, comma-separated (optional)',
    '匹配方式': 'Match mode',
    '输入商家名称或关键词（如 瑞幸）': 'Merchant or keyword (e.g. Starbucks)',
    '选择分类': 'Select category',
    '输入关键词（如 某某存钱罐）': 'Keyword (e.g. Vault)',
    '添加分类': 'Add Category',
    '精确匹配': 'Exact Match',
    '包含关键词': 'Contains',
    '精确': 'Exact',
    '包含': 'Contains',
    '添加 / 更新': 'Add / Update',
    '搜索已保存规则…': 'Search rules…',
    '保存预算': 'Save Budgets',
    '分类与规则改动即时生效': 'Rule changes apply immediately',
    '批量改分类': 'Set Category',
    '批量目标分类': 'Bulk target category',
    '修改分类': 'Change Category',
    '松开鼠标导入账单': 'Drop bill files to import',
    '月份范围预设': 'Range preset',
    '选择月份': 'Select month',
    '开始月份': 'Start month',
    '结束月份': 'End month',
    '交易类型筛选': 'Type filter',
    '分类筛选': 'Category filter',
    '平台筛选': 'Platform filter',
    '排序方式': 'Sort order',
    '全选当前显示': 'Select all visible',
    '点击切换金额排序': 'Click to toggle amount sort',
    '流水明细': 'Transactions',

    // Mail provider setup guides (21 steps from 记账/mail_sync.py)
    '登录网页版 QQ 邮箱，进入「设置 → 账号与安全 → 安全设置」。': 'Sign in to QQ Mail web → Settings → Account & Security.',
    '找到「POP3/IMAP/SMTP/Exchange/CardDAV 服务」，开启「IMAP/SMTP 服务」。': 'Enable "IMAP/SMTP service" under POP3/IMAP/SMTP.',
    '按提示完成验证后，复制生成的 16 位授权码填入上方（不要填 QQ 登录密码）。': 'Complete verification and paste the 16-char auth code above (not your login password).',
    '登录网页版 163 邮箱，进入「设置 → POP3/SMTP/IMAP」。': 'Sign in to 163 Mail web → Settings → POP3/SMTP/IMAP.',
    '登录网页版 126 邮箱，进入「设置 → POP3/SMTP/IMAP」。': 'Sign in to 126 Mail web → Settings → POP3/SMTP/IMAP.',
    '开启「IMAP/SMTP 服务」并完成手机安全验证。': 'Enable "IMAP/SMTP service" and finish phone verification.',
    '点击「新增授权密码」，复制生成的授权码填入上方。': 'Click "New Auth Password" and paste the code above.',
    '打开 Google 账号安全设置，确认已开启「两步验证」。': 'Open Google Account Security and enable 2-Step Verification.',
    '搜索并进入「应用专用密码（App passwords）」。': 'Search for and open "App passwords".',
    '新建一个名为 Prisvest 的应用专用密码，将 16 位密码填入上方。': 'Create an app password named Prisvest and paste the 16-char code above.',
    '登录 Microsoft 账号安全设置，确认已开启双重验证。': 'Open Microsoft Account Security and enable two-step verification.',
    '在「高级安全选项」中创建「应用密码（App password）」（若个人账号强制 OAuth2 禁用应用密码，请改用手动导入账单）。':
      'Create an App password under Advanced security (if OAuth2-only, import statements manually).',
    '将生成的应用密码填入上方（IMAP 服务器：outlook.office365.com，端口 993）。':
      'Paste the app password above (IMAP: outlook.office365.com, port 993).',
    '登录 Apple ID 管理页面（account.apple.com），确认已开启「双重认证」。': 'Sign in at account.apple.com and enable Two-Factor Authentication.',
    '在「登录与安全性 → App 专用密码」中生成一个名为 Prisvest 的密码。': 'Under Sign-In & Security → App-Specific Passwords, create one for Prisvest.',
    '填入完整的 @icloud.com 邮箱及该 App 专用密码（IMAP 服务器：imap.mail.me.com，端口 993）。':
      'Enter your full @icloud.com address and app password (IMAP: imap.mail.me.com, port 993).',
    '在邮箱网页端设置中开启 IMAP 服务并获取客户端授权码。': 'Enable IMAP in your mail web settings and generate an app password.',
    '填写服务商提供的 IMAP 服务器域名与 SSL 端口（通常为 993）。': "Enter your provider's IMAP host and SSL port (usually 993).",
    '建议优先使用专门接收账单的副邮箱。': 'Using a dedicated email address for bills is recommended.',

    // Asset classes, categories & presets
    '权益': 'Equity',
    '债券': 'Bond',
    '黄金': 'Gold',
    '现金': 'Cash',
    '其他': 'Other',
    '房租': 'Rent',
    '餐饮': 'Dining',
    '水电燃气': 'Utilities',
    '水电': 'Utilities',
    '住房': 'Housing',
    '通讯': 'Telecom',
    '交通': 'Transport',
    '通勤交通': 'Transport',
    '购物': 'Shopping',
    '网购日用': 'Shopping',
    '日用': 'Daily',
    '娱乐': 'Entertainment',
    '医疗': 'Health',
    '学习': 'Learning',
    '旅行': 'Travel',
    '订阅服务': 'Subscriptions',
    '人情往来': 'Gifts & Social',
    '工资': 'Salary',
    '差旅报销': 'Reimbursement',
    '代付回款': 'Repayment Offset',
    '其他收入': 'Other Income',
    '还款': 'Repayment',
    '退款': 'Refund',
    '汽车养车': 'Auto',
    '宠物': 'Pets',
    '运动健身': 'Fitness',
    '服饰美容': 'Apparel & Beauty',
    '数码家电': 'Tech & Home',
    '亲子家庭': 'Family & Kids',
    '商业保险': 'Insurance',
    '娱乐/医疗/其他': 'Other/Health',
    '宠物/娱乐/其他': 'Pets/Other',
    '宠物/娱乐': 'Pets/Fun',

    // Platforms
    '微信支付': 'WeChat Pay',
    '支付宝': 'Alipay',
    '银行卡': 'Bank Card',
    '建设银行': 'CCB Bank',
    '手动记账': 'Manual',
  };

  // Stage 2: Full-string structured patterns (complete sentences BEFORE short rules!)
  const PATTERNS = [
    // QDII Radar summaries & headers
    [/^QDII\s*雷达\s*\((\d+)\)$/, 'QDII Radar ($1)'],
    [/^(.+?)\s*暂未达标（(.+)）$/, _trQdiiSummary],
    [/^(.+?)\s*出现买入窗口：(.+)$/, _trQdiiSummary],
    [/^(.+?)\s*暂时获取失败：(.+)$/, _trQdiiSummary],
    [/^场外\s*QDII\s*限额（阈值\s*≥¥?([\d,]+)\/天）$/, 'CN QDII Quotas (≥¥$1/day)'],
    [/^场内\s*ETF\s*溢价（阈值\s*≤\+([\d.]+)%）$/, 'Onshore ETF Premium (≤+$1%)'],
    [/^([0-9\-:\s]+)\s*检查\s*·\s*展开明细$/, '$1 · Details'],
    [/^¥([\d,]+)\/天$/, '¥$1/day'],

    // Cashflow & backend cf_label
    [/^记账实际\s*·\s*近\s*(\d+)\s*月（纯工资\s*\/\s*扣报销与回款净消费）$/, 'Actual · Last $1 mo (Salary / Net spend)'],
    [/^记账实际\s*·\s*近\s*(\d+)\s*月（纯工资\s*\/\s*扣报销净消费）$/, 'Actual · Last $1 mo (Salary / Net spend)'],
    [/^按已导入\s*(\d+)\s*个月折算；满\s*12\s*个月后改为真实\s*12\s*个月合计$/, 'Annualized from $1 mo; switches to actual 12 mo total once full'],
    [
      /^口径：月均收入\s*([^；]+)；月均个人消费\s*([^；]+)；月均储蓄\s*([^。]+)。\s*近\s*(\d+)\s*个月记账：总收入\s*([^，]+)(?:，(.+?)（已与账面垫付对冲）)?，净消费\s*([^。]+)。(?:\s*现金安全垫约覆盖\s*([\d.]+)\s*个月消费。)?$/,
      (_, mi, ms, msv, n, ginc, off, net, cov) => {
        const offEn = off ? ` (${_trOffsetList(off)} offset)` : '';
        const covEn = cov ? ` Cash covers ~${cov} mo of spending.` : '';
        return `Avg/mo: income ${mi}, spend ${ms}, savings ${msv}. Last ${n} mo ledger: gross income ${ginc}${offEn}, net spend ${net}.${covEn}`;
      }
    ],
    [
      /^口径：月均收入\s*([^；]+)；月均个人消费\s*([^；]+)；月均储蓄\s*([^。]+)。(?:\s*现金安全垫约覆盖\s*([\d.]+)\s*个月消费。)?$/,
      (_, mi, ms, msv, cov) =>
        `Avg/mo: income ${mi}, spend ${ms}, savings ${msv}.${cov ? ` Cash covers ~${cov} mo of spending.` : ''}`
    ],
    [/^现金安全垫约覆盖\s*([\d.]+)\s*个月消费。$/, 'Cash covers ~${1} mo of spending.'.replace('${1}', '$1')],

    // Expense breakdown headers & notes
    [/^近\s*(\d+)\s*月记账分类(?:\s*·\s*已对冲报销\/回款)?$/, (m, n) =>
      `Last ${n} mo actual${m.includes('已对冲') ? ' · net of offsets' : ''}`],
    [
      /^分类合计\s*([^/]+)\/年（月均\s*([^）]+)）。\s*减去已确认(.+?)\s*→\s*净消费\s*([^/]+)\/年（月均\s*([^）]+)）。$/,
      (_, tot, ma, off, net, nma) => `Category total ${tot}/yr (${ma}/mo). Less ${_trOffsetList(off).replace(/\s*−\s*/g, ' & ')} → net spend ${net}/yr (${nma}/mo).`
    ],
    [
      /^分类合计\s*([^/]+)\/年（月均\s*([^）]+)）。\s*记账实际年化：(.+)。$/,
      (_, tot, ma, list) => `Category total ${tot}/yr (${ma}/mo). Actual annualized: ${_trCatList(list)}.`
    ],
    [/^分类合计\s*([^/]+)\/年（月均\s*([^）]+)）。$/, 'Category total $1/yr ($2/mo).'],

    // Sankey labels, tooltips & footnotes
    [/^近\s*(\d+)\s*月收入$/, 'Last $1 mo Income'],
    [/^近\s*(\d+)\s*个月记账实际\s*·\s*(.+)$/, 'Last $1 mo actual · $2'],
    [/^(.+?)\s*定投$/, '$1 DCA'],
    [/^(.+?)\s*→\s*账面支出（对冲）$/, (_, a) => `${tr(a)} → Gross Spend (offset)`],
    [/^(.+?)\s*→\s*(.+)$/, (m, a, b) => {
      const ta = tr(a), tb = tr(b);
      return (ta !== a || tb !== b) ? `${ta} → ${tb}` : m;
    }],
    [/^([^/→]+)\/([^等→]+)等(\d+)项$/, (_, a, b, n) => `${_trCatToken(a)}/${_trCatToken(b)} +${n} more`],
    [/^([^·]+?)\s*·\s*个人净\s*(.+)$/, '$1 · Net $2'],
    [/^(.+?)\s*·\s*占(.+?)\s*([\d.]+%)$/, (_, a, p, pct) => `${a} · ${pct} of ${tr(p)}`],
    [
      /^工资奖金\s*([^\s+]+)(?:\s*\+\s*通讯补贴\s*([^\s+]+))?\s*\+\s*其他收入\s*(.+)$/,
      (_, sal, allow, oth) => `Salary ${sal}${allow ? ` + Allowance ${allow}` : ''} + Other ${oth}`
    ],
    [
      /^基金\/债券买入\s*([^\s−]+)\s*−\s*卖出\s*([^\s=]+)\s*=\s*净买入\s*([^（]+)（其中动用前期留存\s*([^）]+)）$/,
      'Buys $1 − Sells $2 = Net $3 (incl. $4 from prior savings)'
    ],
    [/^基金\/债券买入\s*([^\s−]+)\s*−\s*卖出\s*(.+)$/, 'Buys $1 − Sells $2'],
    [
      /^差旅报销\s*([^\s+]+)\s*\+\s*代付回款\s*([^，]+)，与账面垫付对冲$/,
      'Reimb. $1 + Offset $2 against gross spend'
    ],
    [
      /^统计窗口\s*([^：]+)：个人净消费\s*([^（]+)（核心\s*([^\s+]+)\s*\+\s*非核心\/大额\s*([^，）]+)(?:，([^）]+))?）；(月均储蓄|月均超支)\s*([^；。]+)(?:；期间投资(净买入|净赎回)\s*([^（]+)（买入\s*([^\s−]+)\s*−\s*卖出\s*([^，）]+)(?:，其中动用前期留存\s*([^）]+))?）)?。$/,
      (_, rng, net, core, nonCore, off, sKind, sVal, iKind, iVal, buy, sell, extra) => {
        const offEn = off ? `, ${_trOffsetList(off)}` : '';
        const sEn = sKind === '月均储蓄' ? `Avg save ${sVal}/mo` : `Avg deficit ${sVal}/mo`;
        let iEn = '';
        if (iKind) {
          iEn = `; net ${iKind === '净买入' ? 'invested' : 'redeemed'} ${iVal} (buy ${buy} − sell ${sell}${extra ? `, ${extra} from reserves` : ''})`;
        }
        return `Window ${rng}: net spend ${net} (core ${core} + non-core/large ${nonCore}${offEn}); ${sEn}${iEn}.`;
      }
    ],
    [
      /^收入按当前口径\s*([^，]+)，支出按年预算\s*([^；]+)；定投按当前月计划\s*×\s*12（([^）]+)）(.*?)；剩余为现金留存。$/,
      (_, inc, sp, parts, scaled) => {
        const pEn = parts === '暂停' ? 'paused' : _trAllocParts(parts);
        return `Income ${inc}, annual budget spend ${sp}; DCA = monthly plan × 12 (${pEn})${scaled ? ' (scaled to savings)' : ''}; remainder kept as cash.`;
      }
    ],

    // Milestones & badges
    [/^可投资金破\s*([\d.]+)万$/, (_, n) => `Portfolio ≥ ${+(Number(n) * 10)}K`],
    [/^可投资金破\s*(.+)$/, 'Portfolio ≥ $1'],
    [/^(.+?)\s*·\s*目标\s*(.+)$/, (_, n, a) => `${tr(n)} · Target ${a}`],
    [/^(.+?)（([\d.]+%)）$/, (_, a, p) => `${tr(a)} (${p})`],
    [/^(\d+)\s*\/\s*(\d+)\s*个月$/, '$1 / $2 mo'],
    [/^([\d.]+)\s*\/\s*(\d+)\s*个月$/, '$1 / $2 mo'],
    [/^([\d-]+)\s*启动$/, 'Starts $1'],
    [
      /^被动收益按\s*FI\s*基数\s*×\s*([\d.]+)%\s*估算，不是实际分红；徽章随数据自动更新。$/,
      'Passive income = FI Base × $1% (estimate, not actual dividends); badges update automatically.'
    ],
    [/^阶段二\s*·\s*4%\s*提款目标（含医保）$/, 'Stage 2 · 4% WR Target (incl. medical)'],
    [/^阶段二\s*·\s*4%\s*提款目标$/, 'Stage 2 · 4% WR Target'],
    [/^主目标\s*·\s*3\.5%\s*安全提款（含医保）$/, 'Main Goal · 3.5% SWR (incl. medical)'],
    [/^主目标\s*·\s*3\.5%\s*安全提款$/, 'Main Goal · 3.5% SWR'],

    // Header, sidebar badges & status
    [/^第\s*(\d+)\s*步\s*\/\s*共\s*(\d+)\s*步$/, 'Step $1 of $2'],
    [/^(\d{4})年0?(\d{1,2})月$/, (_, y, m) => `${y}-${String(m).padStart(2, '0')}`],
    [/^共\s*(\d+)\s*笔消费$/, '$1 expenses'],
    [/^已选\s*(\d+)\s*笔\s*·\s*合计\s*(.+)$/, '$1 selected · Total $2'],
    [/^已选\s*(\d+)\s*笔$/, '$1 selected'],
    [/^合计\s*([\d.]+)%（须为\s*100%）$/, 'Total $1% (must be 100%)'],
    [/^合计\s*([\d.]+)%$/, 'Total $1%'],
    [/^(\d+)\s*笔$/, '$1 txns'],
    [/^(\d+)\s*项$/, '$1 items'],
    [/^(\d+)\s*个月$/, '$1 mo'],
    [/^数据截至\s*(.+?)\s*·\s*本地配置\s*·\s*金额单位：(.+)$/, (_, d, u) => `As of ${d} · Local · Unit: ${_trUnit(u)}`],
    [/^数据截至\s*(.+?)\s*·\s*(.+?)\s*·\s*金额单位：(.+)$/, (_, d, v, u) => `As of ${d} · ${tr(v)} · Unit: ${_trUnit(u)}`],
    [/^数据月份\s*(.+?)\s*·\s*(\d+)\s*个月已导入\s*·\s*金额单位：(.+)$/, (_, p, n, u) => `Period ${_trPeriod(p)} · ${n} mo imported · Unit: ${_trUnit(u)}`],
    [/^数据区间\s*(.+?)（(\d+)\s*个月）\s*·\s*(\d+)\s*个月已导入\s*·\s*金额单位：(.+)$/, (_, p, n1, n2, u) => `Range ${_trPeriod(p)} (${n1} mo) · ${n2} mo imported · Unit: ${_trUnit(u)}`],
    [/^暂无已导入账单\s*·\s*金额单位：(.+)$/, (_, u) => `No bills imported yet · Unit: ${_trUnit(u)}`],
    [/^⚠\s*行情已\s*(\d+)\s*天未更新，请点击「刷新行情」更新$/, '⚠ Quotes stale ($1 days) — click "Refresh Quotes"'],
    [/^(\d+)\s*笔银行卡转出未核对$/, '$1 unmatched bank transfer(s)'],
    [/^(\d+)\s*笔公司入账待确认报销\/奖金$/, '$1 deposit(s) to confirm (reimb./bonus)'],
    [/^本月待办\s*(\d+)(\+?)$/, '$1 to-do$2'],
    [/^(\d+)\s*项本月待办$/, '$1 monthly to-do(s)'],
    [/^提醒\s*(\d+)$/, 'Alert $1'],
    [/^未出净值：(.+)$/, 'Pending NAV: $1'],
    [/^数据更新时间\s*(.+)$/, 'Updated $1'],
    [/^更新中\s*(\d+)%$/, 'Updating $1%'],
    [/^覆盖\s*([\d.]+)\s*个月$/, 'Covers $1 mo'],
    [/^扣负债净覆盖\s*([\d.]+)\s*个?月$/, 'Net coverage $1 mo'],
    [/^FI\s*进度\s*(.+)$/, 'FI Progress $1'],
    [/^在途\s*(.+)$/, 'Pending $1'],

    // Strategy & Rules auto summaries
    [/^实际年化（已扣\s*([\d.]+)%\s*通胀）下到达目标的年龄$/, 'Projected age to reach FI (real return, net of $1% inflation)'],
    [
      /^([\d.]+)%\s*主目标\s*([^\s/]+)\s*\/\s*([^岁]+)岁(?:（含预留医疗\s*([^/]+)\/年，今日购买力）|（今日购买力）)(?:；([\d.]+)%\s*动态提款（坏年削减\s*(\d+)%）([^\s/]+)\s*\/\s*([^岁]+)岁)?(?:；名义等值约\s*(.+))?$/,
      (_, wr1, t1, a1, med, wr2, cut, t2, a2, nom) =>
        `${wr1}% target ${t1} / age ${a1.trim()}${med ? ` (incl. ${med}/yr medical)` : " (today's value)"}` +
        (wr2 ? `; ${wr2}% dynamic (-${cut}% bad yr) ${t2} / age ${a2.trim()}` : '') +
        (nom ? `; nominal ~${nom}` : '')
    ],
    [/^(?:(?:权益|债券|黄金|现金|其他)\s+[\d.]+%(?:\s*\/\s*)?)+$/, m => m.replace(/权益|债券|黄金|现金|其他/g, _trAssetClass)],
    [/^目标权益\s*(\d+)%\s*\/\s*债券\s*(\d+)%（可在「投资设置」细化\s*5\s*类资产配比）$/, 'Target Equity $1% / Bond $2% (customize 5 classes in Settings)'],
    [/^每月\s*(\d+)\s*日固定定投权益\s*([^；]+)；额外收入约\s*(\d+)%\s*用于追加投资$/, 'DCA equity $2 on day $1/mo; invest ~$3% of extra income'],
    [/^每月定投日：(\d+)\s*日（可在「投资设置」维护金额）；额外收入约\s*(\d+)%\s*用于追加投资$/, 'DCA day: $1/mo (set amounts in Settings); invest ~$2% of extra income'],
    [/^当各类别偏离目标超过\s*±([\d.]+)pp\s*时提示再平衡$/, 'Alert when any class drifts beyond ±$1pp from target'],
    [/^推演基准：实际年化\s*([\d.]+)%（按\s*([\d.]+)%\s*通胀折算名义\s*([\d.]+)%）$/, 'Baseline: $1% real return ($3% nominal at $2% inflation)'],

    // Action plan & valuation & reconcile
    [/^([\d.]+%)\s*\/\s*目标\s*([\d.]+%)$/, '$1 / Target $2'],
    [/^超\s*([\d.]+)pp$/, '+$1pp'],
    [/^(?:缺|还差)\s*([\d.]+)pp$/, '-$1pp'],
    [/^(权益|债券|黄金|现金|其他)(超|缺)\s*([\d.]+)pp$/, (_, c, d, n) => `${_trAssetClass(c)} ${d === '超' ? '+' : '-'}${n}pp`],
    [/^(?:(?:权益|债券|黄金|现金|其他)\s+[\d.]+%\/[\d.]+%(?:\s*·\s*)?)+$/, m => m.replace(/权益|债券|黄金|现金|其他/g, _trAssetClass)],
    [/^按既定计划固定金额定投。(权益|债券|黄金|现金|其他)超配\s*([\d.]+)pp，后续新增资金优先补(权益|债券|黄金|现金|其他|低配类别)。$/,
      (_, c1, d, c2) => `Continue regular DCA. ${_trAssetClass(c1)} overweight +${d}pp — direct new cash to ${c2 === '低配类别' ? 'underweight classes' : _trAssetClass(c2)}.`],
    [/^按既定计划固定金额定投。(权益|债券|黄金|现金|其他)低配\s*([\d.]+)pp，后续新增资金优先回补(权益|债券|黄金|现金|其他)。$/,
      (_, c1, d, c2) => `Continue regular DCA. ${_trAssetClass(c1)} underweight -${d}pp — direct new cash to ${_trAssetClass(c2)}.`],
    [/^权益\s*([^·]+?)\s*·\s*债券\s*(.+)$/, 'Equity $1 · Bond $2'],
    [/^沪深300\s*PE\s*([\d.]+)（([\d.]+)%分位）\s*·\s*中证红利股息率\s*([\d.]+)%（([\d.]+)%分位）$/, 'CSI 300 PE $1 ($2% pct.) · CSI Div. $3% ($4% pct.)'],
    [/^当前总资产\s*([^，]+)，按既定计划记录与复盘$/, 'Total assets $1 — keep tracking and reviewing on schedule'],
    [/^权益已回到目标\s*(\d+)%（当前\s*([\d.]+)%），维持既定定投节奏$/, 'Equity back at $1% target (now $2%) — continue regular DCA'],
    [/^权益已回到目标\s*(\d+)%（当前\s*([\d.]+)%），维持既定配置$/, 'Equity back at $1% target (now $2%) — hold target allocation'],
    [/^权益低配\s*([\d.]+)pp，靠新增资金自然回补$/, 'Equity underweight $1pp — rebalance with new cash'],
    [/^权益超配\s*([\d.]+)pp，新增资金可优先补低配类别$/, 'Equity overweight $1pp — direct new cash to underweight classes'],
    [/^(.+?)。权益低配\s*([\d.]+)pp，靠新增资金自然回补$/, (_, p, d) => `${tr(p)}. Equity underweight ${d}pp — rebalance with new cash`],
    [/^(.+?)。距目标还差\s*([\d.]+)pp$/, (_, p, d) => `${tr(p)}. ${d}pp below target`],
    [/^(.+?)。已超目标\s*([\d.]+)pp，暂不加码$/, (_, p, d) => `${tr(p)}. ${d}pp above target — pause adding`],
    [/^按既定计划固定金额定投。权益低配\s*([\d.]+)pp，暂停债券定投，靠新增资金回补。$/, 'Continue regular DCA. Equity underweight $1pp — pause bond DCA and catch up.'],
    [/^按既定计划固定金额定投。权益超配\s*([\d.]+)pp，后续新增资金优先补债券。$/, 'Continue regular DCA. Equity overweight $1pp — direct new cash to bonds.'],
    [/^按既定计划固定金额定投。权益\s*([\d.]+)%\s*接近目标\s*(\d+)%，按计划定投。$/, 'Continue regular DCA. Equity $1% near $2% target.'],
    [/^当前记账数据仅\s*(\d+)\s*个月，满\s*6\s*个月后将自动替代预算基线计算年收支$/, 'Only $1 mo imported — replaces budget baseline at 6 mo'],
    [/^当前仅有\s*(\d+)\s*个月记账数据，满\s*6\s*个月后将自动替代预算基线，建议继续导入或补录账单。$/, 'Only $1 mo of ledger bills — replaces budget baseline at 6 mo.'],
    [/^年收入与消费已自动关联记账（近\s*(\d+)\s*个月年化：收入\s*([^·]+?)\s*·\s*消费\s*([^）]+)）$/, 'Linked to ledger (last $1 mo annualized: income $2 · spend $3)'],
    [/^沪深300\s*PE\s*([\d.]+)（([\d.]+)%分位）$/, 'CSI 300 PE $1 ($2% pct.)'],
    [/^中证红利股息率\s*([\d.]+)%（([\d.]+)%分位）$/, 'CSI Div. yield $1% ($2% pct.)'],
    [/^暂无持仓\s*\/\s*目标\s*(\d+)%$/, 'No holdings / Target $1%'],
    [/^近\s*(\d+)\s*个月核心消费月均\s*([^>]+)>\s*([^，]+)，建议重算\s*FI\s*支出基线$/, 'Last $1 mo core spend avg $2 > $3 — review FI baseline'],
    [/^(\d{4}-\d{2})\s+(.+?)，请去投资页「校准」核对份额$/, (_, ym, body) =>
      `${ym}: ${body
        .replace(/投资买入\s*/g, 'buys ')
        .replace(/赎回\s*/g, 'sells ')
        .replace(/与定投计划\s*/g, 'vs DCA plan ')
        .replace(/\s*相差\s*/g, ' diff ')
        .replace(/、/g, ', ')
        .replace(/，/g, ', ')} — check shares in Reconcile`],

    // Projection, FI matrix, Post-FI, Stress test & Tables
    [
      /^历史抽样\s*·\s*(.+?)：到达年龄\s*P25\s*\/\s*P50\s*\/\s*P75\s*为\s*([^\s/]+)\s*\/\s*([^\s/]+)\s*\/\s*([^\s岁]+)\s*岁(?:，全历史中位\s*([^\s岁]+)\s*岁)?；阴影为同期余额\s*P25–P75\s*区间。$/,
      (_, basis, p25, p50, p75, full) =>
        `Bootstrap (${basis === '2009+去极端' ? '2009+ trimmed' : basis}): FI age P25/P50/P75 = ${p25}/${p50}/${p75}${full ? `, full-history median ${full}` : ''}; band shows P25–P75 balance.`
    ],
    [/^预期资产\s*(.+)$/, 'Projected $1'],
    [/^(\d+)\s*岁\s*FI$/, 'FI at age $1'],
    [/^(\d+)\s*岁未达标$/, 'Not reached by age $1'],
    [/^(\d+)\s*岁起\s*·\s*今日购买力（含医保\s*([^/]+)\/年）$/, "From age $1 · today's value (incl. $2/yr medical)"],
    [/^(\d+)\s*岁起\s*·\s*今日购买力$/, "From age $1 · today's value"],
    [/^固定\s*([\d.]+)%\s*提款$/, 'Fixed $1% withdrawal'],
    [/^(\d+)\s*岁后按\s*([\d.]+)%\s*提款$/, 'After age $1: $2% withdrawal'],
    [/^(\d+)\s*岁后\s*([\d.]+)%：(\d+)\s*岁\s*([^｜]+?)(?:\s*｜\s*(.+))?$/, (_, sw, rate, end, bal, tail) => {
      let tailEn = '';
      if (tail) {
        let t = tail;
        for (let i = 0; i < INLINE_RULES.length; i++) {
          if (!HAS_CJK_RE.test(t)) break;
          t = t.replace(INLINE_RULES[i][0], INLINE_RULES[i][1]);
        }
        tailEn = ' | ' + _cleanPunctuation(t);
      }
      return `After age ${sw} (${rate}%): age ${end} = ${bal}${tailEn}`;
    }],
    [/^([\d.]+)%\s*提款\s*(.+)$/, '$1% draw $2'],
    [/^(\d+)\s*岁后\s*([\d.]+)%\s+([^：｜]+)$/, 'After $1 ($2%) $3'],
    [/^（少\s*([^）]+)）$/, ' (−$1)'],
    [/^固定支出\s*([^/：]+)\/年：(\d+)\s*岁\s*(.+)$/, 'Fixed $1/yr: age $2 = $3'],
    [/^已联动\s*FI\s*增长曲线：月存\s*([^·]+?)\s*·\s*年化\s*([\d.]+)%$/, 'Applied to chart: save $1/mo · $2% return'],
    [/^FI\s*增长投影（([\d.]+)%）$/, 'FI Projection ($1%)'],
    [/^(\d+)\s*岁$/, 'Age $1'],
    [/^约\s*(\d+)\s*岁$/, '~Age $1'],
    [/^已跌破\s*([\d.]+)pp$/, 'breached by $1pp'],
    [/^焦虑线：可投资金\s*−30%\s*≈\s*权益跌\s*([\d.]+)%，?$/, 'Stress line (-30% portfolio ≈ -$1% equity): '],
    [/^焦虑线：可投资金\s*−30%\s*≈\s*权益跌\s*([\d.]+)%，距触发还有\s*([\d.]+)pp（权益再跌\s*([\d.]+)%）$/, 'Stress line (-30% portfolio ≈ -$1% equity): $2pp buffer (-$3% more)'],
    [/^需买入权益\s*(.+)$/, 'Buy equity $1'],
    [/^([^（]+)（−([\d.]+)%）$/, '$1 (−$2%)'],

    // Calibrate, Bonus & Investment settings modals
    [/^持仓成本（([^）]+)）$/, 'Cost Basis ($1)'],
    [/^目标：(.+)$/, 'Goal: $1'],
    [/^已对冲(.+)$/, (_, rest) => 'Offset: ' + rest.replace(/报销\s*/g, 'reimb. ').replace(/回款\s*/g, 'offset ')],
    [/^含补贴\s*([^，]+)(?:，不含报销)?$/, (m, amt) => `Incl. allow. ${amt}${m.includes('不含报销') ? ' (excl. reimb.)' : ''}`],
    [/^不含报销$/, 'Excl. reimb.'],
    [/^应急金（([^）]+)）$/, 'Emergency Cash ($1)'],
    [/^负债（([^）]+)）$/, 'Debt ($1)'],
    [/^金额（([^）]+)）$/, 'Amount ($1)'],
    [/^按当前月均消费\s*([^，]+)，约覆盖\s*([\d.]+)\s*个月$/, 'At avg spend $1/mo, covers ~$2 mo'],
    [/^建议追加投资总额（(\d+)%）$/, 'Suggested Invest Total ($1%)'],
    [/^买入\s+(.+)\s+\(([^)]+)\)$/, 'Buy $1 ($2)'],
    [/^近\s*(\d+)\s*月实记收支$/, 'Last $1 mo actual'],
    [/^([\d.]+)\s*倍年支出（含医疗）$/, '$1× annual spend (incl. medical)'],
    [/^([\d.]+)\s*倍年支出$/, '$1× annual spend'],
    [/^按当前投资仓\s*(.+?)\s*起算$/, 'Starting from $1 invested'],
    [/^共\s*(\d+)\s*项持仓\s*·\s*投资\s*(.+?)\s*·\s*应急金\s*(.+?)\s*·\s*月定投\s*(.+)$/, '$1 holdings · Invested $2 · Cash $3 · DCA $4'],
    [/^(\d{4}-\d{2}-\d{2})\s*申购\s*([^，]+)，预计\s*(\d{4}-\d{2}-\d{2})\s*起计收益$/, 'Bought $2 on $1, settles est. $3'],
    [/^(\d{4}-\d{2}-\d{2})\s*确认，([\d.]+)\s*份，已并入$/, 'Confirmed $1: $2 shares merged'],

    // Welcome validation & import report
    [/^确认从「(.+)」恢复数据？\n\n恢复完成后将直接进入主界面。$/, 'Restore from "$1"?\n\nEnters the app immediately after restore.'],
    [/^已恢复\s*(\d+)\s*个数据文件，正在进入…$/, 'Restored $1 file(s), entering…'],
    [/^已恢复\s*(\d+)\s*个数据文件，已还原\s*(\d+)\s*个邮箱账号（请补充授权码）$/, 'Restored $1 file(s) & $2 mail account(s) (add app passwords)'],
    [/^已恢复\s*(\d+)\s*个数据文件$/, 'Restored $1 file(s)'],
    [/^检测到本地已导入\s*(\d+)\s*个月账单，完成向导后将自动关联收支统计。$/, 'Detected $1 mo of local bills — linked automatically after setup.'],
    [/^新增\s*(\d+)\s*笔$/, '$1 added'],
    [/^核对\s*(\d+)\s*笔$/, '$1 matched'],
    [/^重复跳过\s*(\d+)\s*笔$/, '$1 skipped'],
    [/^异常\s*(\d+)\s*项$/, '$1 error(s)'],
    [/^输入密码（(.+)）$/, 'Password ($1)'],
    [/^第\s*(\d+)\s*行持仓名称不能为空$/, 'Row $1: holding name required'],
    [/^持仓名称重复：(.+)$/, 'Duplicate holding name: $1'],
    [/^代码格式无效：(.+?)（需\s*6\s*位基金代码或股票\/ETF\s*代码）$/, 'Invalid code: $1 (use 6-digit CN fund or ticker)'],
    [/^代码重复：(.+)$/, 'Duplicate code: $1'],
    [/^(.+?)\s*的金额、成本或定投不能为负数$/, '$1: value, cost, and DCA must be ≥ 0'],
    [/^(.+?)\s*的申购费率须在\s*0%–10%\s*之间$/, '$1: fee rate must be 0%–10%'],

    // Books KPI, insights, drawers, notices & table
    [/^工资\s*(.+?)\s*·\s*其他收入\s*(.+)$/, 'Salary $1 · Other $2'],
    [/^毛支出\s*(.+?)\s*·\s*退款\s*(.+?)\s*·\s*较近(\d+)月均\s*(.+)$/, 'Gross $1 · Refunds $2 · vs $3M avg $4'],
    [/^毛支出\s*(.+?)\s*·\s*退款\s*(.+)$/, 'Gross $1 · Refunds $2'],
    [/^账面\s*(.+?)\s*−\s*报销\s*(.+?)\s*·\s*退款\s*(.+?)(?:\s*·\s*较近(\d+)月均\s*(.+))?$/,
      (_, g, r, ref, n, diff) => `Gross ${g} − Reimb. ${r} · Refunds ${ref}${n ? ` · vs ${n}M avg ${diff}` : ''}`],
    [/^(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日\s*·\s*(.+?)(?:\s*·\s*(\d+)\s*笔)?$/,
      (_, y, mo, d, amt, cnt) => `${y ? y + '-' : ''}${y ? String(mo).padStart(2, '0') : mo}${y ? '-' : '/'}${y ? String(d).padStart(2, '0') : d} · ${amt}${cnt ? ` · ${cnt} txns` : ''}`],
    [/^(\d{4})年0?(\d{1,2})月\s*·\s*收入\s*([^·]+?)\s*·\s*支出\s*([^·]+?)(?:\s*·\s*(.+))?$/,
      (_, y, m, inc, exp, tail) => {
        const ym = `${y}-${String(m).padStart(2, '0')}`;
        const tEn = tail ? ` · ${_trOffsetList(tail)}` : '';
        return `${ym} · Income ${inc} · Spend ${exp}${tEn}`;
      }],
    [/^([^\s·]+)\s*·\s*((?:HK|NT|S|A|C)?[$¥€£][\d,.]+\s*\([\d.]+%\)\s*·\s*\d+\s*笔.*)$/,
      (_, cat, rest) => {
        let r = rest;
        for (let i = 0; i < INLINE_RULES.length; i++) {
          if (!HAS_CJK_RE.test(r)) break;
          r = r.replace(INLINE_RULES[i][0], INLINE_RULES[i][1]);
        }
        return `${_trCatToken(cat)} · ${r}`;
      }],
    [/^(.+?)\s+异常$/, '$1 Spike'],
    [/^收入\s+([\d.,]+[KM万]?)$/, 'Income $1'],
    [/^支出\s+([\d.,]+[KM万]?)$/, 'Spend $1'],
    [/^月均\s*(.+?)（账面\s*(.+?)）·\s*共\s*(\d+)\s*笔消费$/, 'Avg $1/mo (gross $2) · $3 expenses'],
    [/^月均\s*(.+?)\s*·\s*共\s*(\d+)\s*笔消费$/, 'Avg $1/mo · $2 expenses'],
    [/^·\s*当月报销入账\s*(.+)$/, '· Reimb. received $1'],
    [/^收入\s*[-−]\s*支出（净额）$/, 'Income − Expenses (net)'],
    [/^未计入收支：还款\s*(.+?)\s*·\s*内部划转\s*(.+?)（投资已单独列示）$/, 'Excluded: Repayment $1 · Transfers $2 (investments listed separately)'],
    [/^撤销最近一次导入（(.*?)，共\s*(\d+)\s*笔）$/, 'Undo last import ($1, $2 txns)'],
    [/^已撤销\s*(\d+)\s*笔导入流水$/, 'Undid $1 imported txns'],
    [/^已批量更新\s*(\d+)\s*笔$/, 'Updated $1 txns'],
    [/^缺\s*(\d+)\s*份$/, '$1 missing'],
    [/^(\d+)\/(\d+)\s*完整$/, '$1/$2 complete'],
    [/^固定支出\s*(\d+)\s*项\s*·\s*(.+)$/, 'Recurring: $1 items · $2'],
    [/^(\d+)\s*项\s*·\s*([^·]+?)\/月(?:\s*·\s*(\d+)\s*涨价)?$/, (_, n, amt, up) =>
      `${n} items · ${amt}/mo${up ? ` · ${up} price hike` : ''}`],
    [/^已覆盖\s*(\d+)\/(\d+)\s*个渠道月\s*·\s*0\s*笔表示该月未导入或无流水$/, '$1/$2 channel-months covered · 0 means not imported or empty'],
    [/^共\s*(\d+)\s*项\s*·\s*约\s*([^/]+)\/月（年化\s*([^）]+)）(?:\s*·\s*已忽略\s*(\d+)\s*项)?$/, (_, n, m, y, dis) =>
      `${n} items · ~${m}/mo (${y}/yr)${dis ? ` · ${dis} ignored` : ''}`],
    [/^(.+?)\s*·\s*已出现\s*(\d+)\s*个月\s*·\s*约每月\s*(\d+)\s*日\s*·\s*最近\s*(.+)$/, (_, cat, mc, d, dt) =>
      `${_trCatToken(cat)} · ${mc} mo · ~day ${d} · last ${dt}`],
    [/^恢复已忽略的\s*(\d+)\s*项$/, 'Restore $1 ignored item(s)'],
    [/^银行转出（合计\s*(.+?)）未计入支出，可能是房租、转给个人或充值。$/, ' bank transfer(s) ($1) excluded from spend (rent, transfer, or top-up?).'],
    [/^有\s*(\d+)\s*笔银行转出（合计\s*(.+?)）未计入支出.*$/, '$1 bank transfer(s) ($2) excluded from spending.'],
    [/^银行卡「其他款项」（合计\s*(.+?)）待确认入账类型（如奖金或报销）。$/, ' bank "Other deposit" ($1) pending confirmation (bonus or reimb.?).'],
    [/^有\s*(\d+)\s*笔银行卡「其他款项」（合计\s*(.+?)）待确认入账类型（如奖金或报销）。$/, '$1 bank "Other deposit" ($2) pending confirmation (bonus or reimb.?).'],
    [/^净额，退款已冲减\s*·\s*共\s*(\d+)\s*类，滚轮查看更多$/, 'Net of refunds · $1 categories (scroll for more)'],
    [/^(.+?)\s*·\s*每日折线$/, '$1 · Daily line'],
    [/^(\d+)日$/, 'D$1'],
    [/^(\d+)月$/, (_, m) => ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][+m - 1] || `${m}M`],
    [/^(\d+)\s*笔（含已核对\s*(\d+)）\s*·\s*合计\s*([^·]+?)(?:\s*·\s*(.+))?$/,
      (_, n, m, tot, tail) => {
        let tEn = '';
        if (tail) {
          let r = '· ' + tail;
          for (let i = 0; i < INLINE_RULES.length; i++) {
            if (!HAS_CJK_RE.test(r)) break;
            r = r.replace(INLINE_RULES[i][0], INLINE_RULES[i][1]);
          }
          tEn = ' ' + _cleanPunctuation(r);
        }
        return `${n} txns (${m} matched) · Total ${tot}${tEn}`;
      }],
    [/^(\d+)\s*笔\s*·\s*合计\s*([^·]+?)(?:\s*·\s*(.+))?$/,
      (_, n, tot, tail) => {
        let tEn = '';
        if (tail) {
          let r = '· ' + tail;
          for (let i = 0; i < INLINE_RULES.length; i++) {
            if (!HAS_CJK_RE.test(r)) break;
            r = r.replace(INLINE_RULES[i][0], INLINE_RULES[i][1]);
          }
          tEn = ' ' + _cleanPunctuation(r);
        }
        return `${n} txns · Total ${tot}${tEn}`;
      }],
    [/^已导出\s*(\d+)\s*笔\s*CSV$/, 'Exported $1 rows to CSV'],
    [/^Prisvest_账单_(.+)\.csv$/, 'Prisvest_Ledger_$1.csv'],
    [/^已更新分类（共\s*(\d+)\s*笔）$/, 'Updated category ($1 txns)'],
    [/^共新增\s*(\d+)\s*笔，银行与平台核对\s*(\d+)\s*笔，重复跳过\s*(\d+)\s*笔。(.+)$/, (_, a, m, d, tail) => `Added ${a}, matched ${m}, skipped ${d} duplicate(s). ${tr(tail.trim())}`],
    [/^共新增\s*(\d+)\s*笔，银行与平台核对\s*(\d+)\s*笔，重复跳过\s*(\d+)\s*笔。$/, 'Added $1, matched $2, skipped $3 duplicate(s).'],
    [/^跳过\s*(\d+)\s*行无效数据。(.+)$/, (_, n, tail) => `Skipped ${n} invalid row(s). ${tr(tail.trim())}`],
    [/^跳过\s*(\d+)\s*行无效数据。$/, 'Skipped $1 invalid row(s).'],
    [/^忽略压缩包内\s*(\d+)\s*个非账单文件。(.+)$/, (_, n, tail) => `Ignored ${n} non-bill file(s) in archive. ${tr(tail.trim())}`],
    [/^忽略压缩包内\s*(\d+)\s*个非账单文件。$/, 'Ignored $1 non-bill file(s) in archive.'],
    [/^原始文件已自动归档到\s*(.+)。$/, 'Original files archived to $1.'],
    [/^已设\s*(\d+)\s*项\s*·\s*合计\s*(.+)\/月$/, '$1 cap(s) set · Total $2/mo'],
    [/^(\d+)\s*\/\s*(\d+)\s*条$/, '$1 / $2 rules'],
    [/^共\s*(\d+)\s*条$/, '$1 rules'],
    [/^已保存规则并刷新\s*(\d+)\s*笔历史流水$/, 'Rule saved & updated $1 historical txn(s)'],
    [/^已更新关键词并将\s*(\d+)\s*笔历史流水转为内部划转$/, 'Keywords saved & tagged $1 historical txn(s)'],
    [/^([+✓])\s*(.+)$/, (m, sym, cat) => Object.prototype.hasOwnProperty.call(CAT_MAP, cat.trim()) ? `${sym} ${CAT_MAP[cat.trim()]}` : m],
    [/^已添加分类「(.+)」$/, (_, c) => `Added category "${_trCatToken(c)}"`],
    [/^删除消费分类「(.+)」？（已入账的历史流水不会被删除）$/, (_, c) => `Delete category "${_trCatToken(c)}"? (Existing transactions stay intact.)`],
    [/^已删除分类「(.+)」$/, (_, c) => `Deleted category "${_trCatToken(c)}"`],

    // Mail sync dynamic strings
    [/^已同步邮箱（(\d+)）·\s*点击切换要查看和操作的邮箱$/, 'Connected Accounts ($1) · click to switch'],
    [/^已同步邮箱（(\d+)）$/, 'Connected Accounts ($1)'],
    [/^已忽略（(\d+)）·\s*展开可单条恢复$/, 'Ignored ($1) · expand to restore'],
    [/^（检测到\s*(\d+)\s*封旧版已忽略记录，$/, ' ($1 legacy ignored record(s), '],
    [/^该邮箱暂无待处理账单，点击上方「拉取账单」检查新邮件。$/, 'No pending bills. Click "Sync" to check for new mail.'],
    [/^正在编辑邮箱：(.+)$/, 'Editing account: $1'],
    [/^(.+?)\s*3\s*步获取授权码：$/, (_, name) => `${_trProviderName(name)} — 3-step setup:`],
    [/^提示：(.+?)账单每次导出密码均随机生成，不支持记住密码$/, (_, p) => `Note: ${_trPlatformName(p)} uses random passwords each export — cannot be saved`],
    [/^(.*?)上次同步：(.+)$/, '$1Last sync: $2'],
    [/^(.*?)尚未同步$/, '$1Not synced yet'],
    [/^确定移除邮箱\s*(.+?)\s*及其待处理暂存附件？$/, 'Remove account $1 and its staged attachments?'],
    [/^已移除邮箱：(.+)$/, 'Removed account: $1'],
    [/^已删除\s*(.+?)\s*的记住密码$/, 'Deleted saved password for $1'],
    [/^连接成功！收件箱共\s*(\d+)\s*封邮件（耗时\s*(\d+)ms，只读模式）$/, 'Connected! $1 inbox emails ($2ms, read-only)'],
    [/^已更新邮箱设置：(.+)$/, 'Updated mail account: $1'],
    [/^已保存同步邮箱：(.+)$/, 'Saved mail account: $1'],
    [/^正在连接\s*(.+?)\s*并扫描账单邮件（只读模式）…$/, 'Connecting to $1 & scanning (read-only)…'],
    [/^解密入库成功：新增\s*(\d+)\s*笔，重复\s*(\d+)\s*笔(.*)$/, (_, a, d, tail) => `Imported: ${a} added, ${d} dup${tail ? tr(tail) : ''}`],
    [/^（含自动解密\s*(\d+)\s*份）$/, ' ($1 auto-unlocked)'],
    [/^；(\d+)\s*个附件解析失败（(.+?)：(.+?)）$/, '; $1 attachment(s) failed ($2: $3)'],
    [/^；(\d+)\s*个邮箱失败（(.+?)：(.+?)）$/, '; $1 account(s) failed ($2: $3)'],
    [/^(.+?)\s*同步完成$/, '$1 sync complete'],
    [/^(.+?)：自动入库\s*(\d+)\s*笔，待处理\s*(\d+)\s*项$/, (_, lbl, imp, pend) => `${tr(lbl)}: ${imp} imported, ${pend} pending`],
    [/^(.+?)：扫描\s*(\d+)\s*封，自动入库\s*(\d+)\s*笔(.*?)，新增待处理\s*(\d+)\s*项(.*)$/, (_, lbl, sc, imp, auto, pend, rest) =>
      `${tr(lbl)}: scanned ${sc}, imported ${imp}${tr(auto)}, ${pend} pending${tr(rest)}`],

    // Updater & FX status
    [/^发现新版本\s*v(.+)$/, 'New version v$1 available'],
    [/^新版\s*v(.+)$/, 'New v$1'],
    [/^当前版本：$/, 'Current: '],
    [/^→\s*最新版本：$/, '→ Latest: '],
    [/^检查失败：(.+)$/, (_, rest) => `Check failed: ${tr(rest)}`],
    [/^含\s*(\d+)\s*项手动覆盖$/, '$1 manual override(s)'],
    [/^确定从「(.+)」恢复本地数据？$/, 'Restore local data from "$1"?'],
    [/^确认从「(.+)」恢复数据？$/, 'Restore data from "$1"?'],
    [/^确定撤销「(.+?)」的全部流水？$/, 'Undo all transactions from "$1"?'],
    [/^(.+?)（共\s*(\d+)\s*笔）$/, '$1 ($2 txns)'],
    [/^(\d+)\s*笔(?:（含已核对\s*(\d+)）)?\s*·\s*净支出\s*(.+)$/, (_, n, dup, rest) => {
      const trail = /\s*·\s*$/.test(rest) ? ' ·' : '';
      const body = rest.replace(/\s*·\s*$/, '');
      const parts = body.split(/\s*·\s*/).filter(Boolean).map((part, idx) => {
        if (idx === 0) return `Net spend ${part}`;
        let pm;
        if ((pm = part.match(/^收入\s*(.+)$/))) return `Income ${pm[1]}`;
        if ((pm = part.match(/^差旅报销\s*([^（]+)(?:（含补贴\s*([^）]+)）)?$/))) {
          return `Reimb. ${pm[1].trim()}${pm[2] ? ` (incl. allow. ${pm[2]})` : ''}`;
        }
        if ((pm = part.match(/^代付回款\s*(.+)$/))) return `Offset ${pm[1]}`;
        if ((pm = part.match(/^(.+?)\s+(\d+)\s*笔\s*(.+)$/))) return `${_trCatToken(pm[1])} ${pm[2]} txns ${pm[3]}`;
        return tr(part);
      });
      return `${n} txns${dup ? ` (${dup} matched)` : ''} · ${parts.join(' · ')}${trail}`;
    }],
    [/^(.+?)\s*拉取失败：(.+)$/, '$1 sync failed: $2'],
    [/^更新于\s*(.+)$/, (_, d) => `Updated ${d === '内置参考' ? 'built-in' : d}`],
    [/^1\s*单位外币折合\s*([A-Z]+)\s*·\s*(.+?)（([^，）]+)(?:，含\s*(\d+)\s*项手动)?）$/, (_, base, upd, src, ov) =>
      `1 unit → ${base} · ${upd === '内置参考' ? 'built-in' : upd} (${src}${ov ? `, ${ov} manual` : ''})`],
    [/^已切换主币种为\s*([A-Z]+)，正在刷新…$/, 'Switched currency to $1, reloading…'],
    [/^更新完成（([^）]+)）$/, 'Updated ($1)'],
    [/^已复制到?剪贴板.*$/, 'Copied to clipboard'],
    [/^今日购买力，名义约\s*(.+)$/, "today's value, nominal ~$1"],
    // Generic "<label> <money>(<detail>)" for Sankey rect data-tip (keep near end)
    [/^(.+?)\s+((?:HK|NT|S|A|C)?[$¥€£][\d,.]+)(?:（(.+)）)?$/, (m, label, amt, detail) => {
      const tl = tr(label);
      const td = detail ? tr(detail) : '';
      if (tl === label && (!detail || td === detail)) return m;
      return detail ? `${tl} ${amt} (${td})` : `${tl} ${amt}`;
    }],
    // Generic error / status prefix toasts (keep at end)
    [/^导入结果：(.+)$/, (_, rest) => 'Import result: ' + rest.split(/\s*·\s*/).map(p => tr(p.trim())).join(' · ')],
    [/^(保存失败|加载失败|更新失败|导入失败|拖拽导入失败|读取文件失败|恢复失败|恢复备份失败|撤销失败|移除失败|删除失败|添加失败|清除失败|测试失败|拉取失败|忽略失败|批量修改失败|调换顺序失败|备份导出失败|打开文件夹失败|切换币种失败|刷新汇率失败|刷新失败|跳过失败|操作失败|读取邮箱配置失败|检查失败)：(.+)$/,
      (_, p, rest) => `${tr(p + '：')}${tr(rest)}`],
    [/^已记入\s+(.+)$/, 'Saved to $1'],
  ];

  // Stage 3: Safe composable phrase rules (longest first, NO bare single-word asset/budget tokens!)
  const INLINE_RULES = [
    [/（今日购买力，名义约\s*([^）]+)）/g, " (today's value, nominal ~$1)"],
    [/（含医保\s*([^/）]+)\/年）/g, ' (incl. medical $1/yr)'],
    [/今日购买力/g, "today's value"],
    [/（元）/g, ' (CNY)'],
    [/\(元\)/g, '(CNY)'],
    [/（已与账面垫付对冲）/g, ' (offset against gross)'],
    [/扣负债净覆盖\s*([\d.]+)\s*个?月/g, 'Net coverage $1 mo'],
    [/\(([\d.]+)\s*月\)/g, '($1 mo)'],
    [/(\d+)\s*岁前未达\s*FI/g, 'No FI by age $1'],
    [/(\d+)\s*岁未达标/g, 'Not reached by age $1'],
    [/(\d+)\s*岁起/g, 'From age $1'],
    [/(\d+)\s*岁后按\s*([\d.]+)%\s*提款/g, 'After age $1: $2% withdrawal'],
    [/(\d+)\s*岁后\s*([\d.]+)%/g, 'After age $1 ($2%)'],
    [/固定\s*([\d.]+)%\s*提款/g, 'Fixed $1% withdrawal'],
    [/固定支出\s*([^/：]+)\/年/g, 'Fixed spend $1/yr'],
    [/(\d+)\s*岁存活率（([^退休]+)退休滑行，2009\+\/全历史）：/g, 'Age $1 survival ($2 glide, 2009+/all): '],
    [/(\d+)\s*岁历史存活率（2009\+\/全历史）：/g, 'Age $1 survival (2009+/all): '],
    [/4%动态/g, '4% dynamic'],
    [/（若硬扛([^：]+)：/g, ' (if fixed $1: '],
    [/(\d{4})年0?(\d{1,2})月/g, (_, y, m) => `${y}-${String(m).padStart(2, '0')}`],
    [/^实时\s*·\s*/g, 'Live · '],
    [/^快照\s*/g, 'Snapshot '],
    [/部分沿用旧缓存/g, 'some cached'],
    [/^估\s+/g, 'Est. '],
    [/^目标\s+/g, 'Goal '],
    [/^昨日\s+/g, 'Prev day '],
    [/^更新于\s+/g, 'Updated '],
    [/^每月\s*(\d+)\s*日/g, 'Day $1 / mo'],
    [/^净值基准\s+/g, 'NAV date '],
    [/^净值日\s+/g, 'NAV date '],
    [/^点击快捷校准\s+/g, 'Click to reconcile '],
    [/现金\/货币基金\s*应急金/g, 'Cash / Emergency Fund'],
    [/各类别配置均衡（最大偏离 ≤1pp），按既定计划定投。?/g, 'Allocation balanced (drift ≤1pp). Continue regular DCA.'],
    [/按既定计划固定金额定投。?/g, 'Continue regular DCA. '],
    [/后续新增资金优先回补/g, 'Direct new cash to '],
    [/后续新增资金优先补/g, 'Direct new cash to '],
    [/低配类别/g, 'underweight classes'],
    [/超配\s*([\d.]+)pp/g, ' overweight +$1pp'],
    [/低配\s*([\d.]+)pp/g, ' underweight -$1pp'],
    [/实际年化\s*([\d.]+)%\s*·\s*年存\s*([^\s]+)/g, 'Real return $1% · Save $2/yr'],
    [/月存\s*([^\s×]+)\s*×\s*([\d.]+)%/g, 'Save $1/mo × $2%'],
    [/提前\s*(\d+)\s*年/g, '$1y earlier'],
    [/延后\s*(\d+)\s*年/g, '$1y later'],
    [/复利占比\s*(\d+)%/g, 'Compounding $1%'],
    [/本金投入\s*(\d+)%/g, 'Principal $1%'],
    [/复利收益\s*(\d+)%/g, 'Returns $1%'],
    [/月度快照\s*([^（]+)（共\s*(\d+)\s*期）/g, 'Monthly snapshots $1 ($2 mo)'],
    [/·\s*代付回款\s*/g, '· Offset '],
    [/·\s*当月报销入账\s*/g, '· Reimb. received '],
    [/·\s*差旅报销\s*/g, '· Reimb. '],
    [/（含补贴\s*/g, ' (incl. allow. '],
    [/·\s*报销\s*/g, '· Reimb. '],
    [/·\s*回款\s*/g, '· Offset '],
    [/·\s*预算\s*/g, '· Budget '],
    [/·\s*高于均额\s*/g, '· Above avg '],
    [/含补贴\s*/g, 'incl. allow. '],
    [/毛支出\s*/g, 'Gross '],
    [/净支出\s*/g, 'Net spend '],
    [/较近(\d+)月均\s*/g, 'vs $1M avg '],
    [/已显示\s*(\d+)\s*\/\s*(\d+)\s*笔.*/g, 'Showing $1 / $2 · click to load more'],
    [/另有\s*(\d+)\s*笔银行转出未计入/g, '$1 bank transfer(s) excluded'],
    [/(\d+)\s*笔/g, '$1 txns'],
    [/(\d+)\s*项/g, '$1 items'],
    [/([\d.]+)\s*个月/g, '$1 mo'],
    [/(\d+(?:\.\d+)?)\s*万/g, (_, n) => {
      const k = Number(n) * 10;
      return `${Number.isInteger(k) ? k : Number(k.toFixed(1))}K`;
    }],
    [/\/月/g, '/mo'],
    [/\/年/g, '/yr'],
    [/\/天/g, '/day'],
    [/阶段一/g, 'Stage 1'],
    [/阶段二/g, 'Stage 2'],
    [/主目标/g, 'Main Goal'],
    [/(\d+)\s*岁/g, 'Age $1'],
  ];

  function _cleanPunctuation(str) {
    return str
      .replace(/（/g, ' (')
      .replace(/）/g, ')')
      .replace(/，/g, ', ')
      .replace(/；/g, '; ')
      .replace(/：/g, ': ')
      .replace(/。/g, '.')
      .replace(/、/g, ', ')
      .replace(/「/g, '"')
      .replace(/」/g, '"')
      .replace(/\s+([,.;:)])/g, '$1')
      .replace(/\(\s+/g, '(')
      .replace(/[ \t]{2,}/g, ' ')
      .trim();
  }

  let _lang = 'en';
  let _applying = false;
  let _observer = null;
  let _pending = false;
  const _origText = typeof WeakMap === 'function' ? new WeakMap() : null;
  const _origAttr = typeof WeakMap === 'function' ? new WeakMap() : null;

  function _normLang(v) {
    const s = String(v || '').trim().toLowerCase();
    return s.startsWith('zh') ? 'zh-CN' : 'en';
  }

  function _resolveInitialLang() {
    try {
      const docEl = typeof document !== 'undefined' ? document.documentElement : null;
      const attr = docEl && docEl.getAttribute ? docEl.getAttribute('data-lang') : '';
      if (attr === 'en' || attr === 'zh-CN') return attr;
    } catch (_) {}
    try {
      if (typeof localStorage !== 'undefined') {
        const saved = localStorage.getItem(LANG_KEY);
        if (saved === 'en' || saved === 'zh-CN') return saved;
      }
    } catch (_) {}
    return 'en';
  }

  function tr(str) {
    if (_lang !== 'en' || str == null) return str;
    const s = String(str);
    if (!s || !TRIGGER_RE.test(s)) return s;
    const trimmed = s.trim();
    if (!trimmed) return s;

    // Stage 1: Exact match
    if (Object.prototype.hasOwnProperty.call(EXACT, trimmed)) {
      return s.replace(trimmed, () => EXACT[trimmed]);
    }
    // Category slash lists / amount pairs
    const catSlash = _tryTrCatSlash(trimmed);
    if (catSlash) return s.replace(trimmed, () => catSlash);
    const catAmts = _tryTrCatAmountList(trimmed);
    if (catAmts) return s.replace(trimmed, () => catAmts);

    // Stage 2: Full-string structured patterns (crash-safe per rule)
    for (let i = 0; i < PATTERNS.length; i++) {
      const re = PATTERNS[i][0];
      const rep = PATTERNS[i][1];
      try {
        if (re.test(trimmed)) {
          const repOut = trimmed.replace(re, rep);
          return s.replace(trimmed, () => repOut);
        }
      } catch (_) {}
    }
    // Multi-line fallback (for uiConfirm dialogs)
    if (trimmed.includes('\n')) {
      const ml = trimmed.split('\n').map(line => tr(line)).join('\n');
      if (ml !== trimmed) return s.replace(trimmed, () => ml);
    }
    // Stage 3: Composable phrase rules (crash-safe per rule)
    let out = trimmed;
    for (let i = 0; i < INLINE_RULES.length; i++) {
      if (!HAS_CJK_RE.test(out)) break;
      try {
        out = out.replace(INLINE_RULES[i][0], INLINE_RULES[i][1]);
      } catch (_) {}
    }
    if (out !== trimmed) {
      if (!HAS_CJK_RE.test(out)) out = _cleanPunctuation(out);
      return s.replace(trimmed, () => out);
    }
    return s;
  }

  function _isSkippedEl(el) {
    if (!el || el.nodeType !== 1) return false;
    if (SKIP_TAGS[el.tagName]) return true;
    if (el.hasAttribute && el.hasAttribute('data-no-i18n')) return true;
    if (el.classList) {
      if (
        el.classList.contains('merchant') ||
        el.classList.contains('desc-txt') ||
        (el.classList.contains('note-tag') && !el.classList.contains('is-empty')) ||
        el.classList.contains('hn-t') ||
        el.classList.contains('leg-name')
      ) {
        return true;
      }
    }
    return false;
  }

  function _translateTextNode(node) {
    if (!node || !node.parentElement) return;
    if (_isSkippedEl(node.parentElement)) return;
    if (_lang === 'en') {
      const cur = node.nodeValue;
      if (!cur || !TRIGGER_RE.test(cur)) return;
      const out = tr(cur);
      if (out !== cur) {
        if (_origText && !_origText.has(node)) _origText.set(node, cur);
        node.nodeValue = out;
      }
    } else if (_origText && _origText.has(node)) {
      node.nodeValue = _origText.get(node);
      _origText.delete(node);
    }
  }

  function _translateAttrs(el) {
    if (!el || !el.getAttribute || !el.setAttribute) return;
    const isInput = el.tagName === 'INPUT' || el.tagName === 'TEXTAREA';
    if (!isInput && _isSkippedEl(el)) return;
    let saved = _origAttr ? _origAttr.get(el) : null;
    for (let i = 0; i < ATTR_NAMES.length; i++) {
      const name = ATTR_NAMES[i];
      if (_lang === 'en') {
        const val = el.getAttribute(name);
        if (!val || !TRIGGER_RE.test(val)) continue;
        const out = tr(val);
        if (out !== val) {
          if (_origAttr) {
            if (!saved) { saved = {}; _origAttr.set(el, saved); }
            if (!(name in saved)) saved[name] = val;
          }
          el.setAttribute(name, out);
        }
      } else if (saved && (name in saved)) {
        el.setAttribute(name, saved[name]);
        delete saved[name];
      }
    }
  }

  function _hasSkippedAncestor(node) {
    let p = node && node.parentElement;
    while (p && p.nodeType === 1) {
      if (_isSkippedEl(p)) return true;
      p = p.parentElement;
    }
    return false;
  }

  function applyI18n(root) {
    if (typeof document === 'undefined' || _applying) return;
    const target = root || document.body;
    if (!target) return;
    if (_hasSkippedAncestor(target)) return;
    if (target.nodeType === 1 && _isSkippedEl(target)) {
      if (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA') _translateAttrs(target);
      return;
    }
    _applying = true;
    try {
      if (document.title) {
        if (_lang === 'en') {
          if (!document._origTitle) document._origTitle = document.title;
          document.title = tr(document._origTitle);
        } else if (document._origTitle) {
          document.title = document._origTitle;
        }
      }
      if (target.nodeType === 3) {
        _translateTextNode(target);
        return;
      }
      if (target.nodeType === 1) _translateAttrs(target);
      if (typeof document.createTreeWalker === 'function' && typeof NodeFilter !== 'undefined') {
        const walker = document.createTreeWalker(
          target,
          NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT,
          {
            acceptNode: (n) => {
              if (n.nodeType === 1 && _isSkippedEl(n)) {
                if (n.tagName === 'INPUT' || n.tagName === 'TEXTAREA') _translateAttrs(n);
                return NodeFilter.FILTER_REJECT;
              }
              return NodeFilter.FILTER_ACCEPT;
            }
          }
        );
        let cur;
        while ((cur = walker.nextNode())) {
          if (cur.nodeType === 3) _translateTextNode(cur);
          else if (cur.nodeType === 1) _translateAttrs(cur);
        }
      }
    } finally {
      if (_observer && typeof _observer.takeRecords === 'function') {
        try { _observer.takeRecords(); } catch (_) {}
      }
      _applying = false;
    }
  }

  function _stopObserver() {
    if (_observer) {
      try { _observer.disconnect(); } catch (_) {}
      _observer = null;
    }
  }

  function _startObserver() {
    if (_observer || typeof MutationObserver !== 'function' || typeof document === 'undefined' || !document.body) return;
    const dirty = new Set();
    _observer = new MutationObserver((records) => {
      if (_applying || _lang !== 'en') return;
      for (let i = 0; i < records.length; i++) {
        const rec = records[i];
        if (rec.type === 'childList') {
          const added = rec.addedNodes;
          for (let j = 0; j < added.length; j++) dirty.add(added[j]);
        } else if (rec.target) {
          dirty.add(rec.target);
        }
      }
      if (_pending || !dirty.size) return;
      _pending = true;
      const run = () => {
        _pending = false;
        if (_lang !== 'en') { dirty.clear(); return; }
        const batch = Array.from(dirty);
        dirty.clear();
        for (let k = 0; k < batch.length; k++) {
          const node = batch[k];
          if (node && node.isConnected !== false) applyI18n(node);
        }
      };
      if (typeof requestAnimationFrame === 'function') requestAnimationFrame(run);
      else setTimeout(run, 16);
    });
    _observer.observe(document.body, {
      childList: true,
      subtree: true,
      characterData: true,
      attributes: true,
      attributeFilter: ATTR_NAMES,
    });
  }

  function setLang(lang, opts) {
    const next = _normLang(lang);
    _lang = next;
    try {
      if (typeof document !== 'undefined' && document.documentElement) {
        document.documentElement.setAttribute('lang', next);
        document.documentElement.setAttribute('data-lang', next);
      }
    } catch (_) {}
    if (!opts || opts.save !== false) {
      try { if (typeof localStorage !== 'undefined') localStorage.setItem(LANG_KEY, next); } catch (_) {}
    }
    if (next === 'en') {
      applyI18n(typeof document !== 'undefined' ? document.body : null);
      _startObserver();
    } else {
      _stopObserver();
      applyI18n(typeof document !== 'undefined' ? document.body : null);
    }
    return next;
  }

  _lang = _resolveInitialLang();
  try {
    if (typeof document !== 'undefined' && document.documentElement) {
      document.documentElement.setAttribute('lang', _lang);
      document.documentElement.setAttribute('data-lang', _lang);
    }
  } catch (_) {}

  if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
    const boot = () => {
      if (_lang === 'en') {
        applyI18n(document.body);
        _startObserver();
      }
    };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
    else boot();
  }

  const rootObj = typeof window !== 'undefined' ? window : globalThis;
  rootObj.LANG_KEY = LANG_KEY;
  rootObj.getLang = () => _lang;
  rootObj.isEn = () => _lang === 'en';
  rootObj.tr = tr;
  rootObj.applyI18n = applyI18n;
  rootObj.setLang = setLang;
})();
