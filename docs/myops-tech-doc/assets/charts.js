// MYOPS 技术文档图表与图示初始化
(function () {
  var style = getComputedStyle(document.documentElement);
  var accent = style.getPropertyValue('--accent').trim();
  var accent2 = style.getPropertyValue('--accent2').trim();
  var ink = style.getPropertyValue('--ink').trim();
  var muted = style.getPropertyValue('--muted').trim();
  var rule = style.getPropertyValue('--rule').trim();
  var bg2 = style.getPropertyValue('--bg2').trim();

  // ---------- Mermaid 图示 ----------
  if (window.mermaid) {
    mermaid.initialize({
      startOnLoad: false,
      theme: 'base',
      securityLevel: 'loose',
      themeVariables: {
        fontFamily: '"Bricolage Grotesque", "PingFang SC", "Microsoft YaHei", sans-serif',
        fontSize: '13px',
        primaryColor: bg2,
        primaryTextColor: ink,
        primaryBorderColor: accent,
        secondaryColor: '#eef2f6',
        secondaryTextColor: ink,
        secondaryBorderColor: rule,
        tertiaryColor: bg2,
        tertiaryTextColor: ink,
        lineColor: muted,
        textColor: ink,
        nodeBorder: accent,
        clusterBkg: '#f5f8fa',
        clusterBorder: rule,
        edgeLabelBackground: bg2,
        actorBkg: bg2,
        actorBorder: accent,
        actorTextColor: ink,
        actorLineColor: rule,
        signalColor: muted,
        signalTextColor: ink,
        labelBoxBkgColor: bg2,
        labelBoxBorderColor: accent,
        labelTextColor: ink,
        loopTextColor: ink,
        noteBkgColor: '#eef7f4',
        noteBorderColor: accent2,
        noteTextColor: ink,
        attributeBackgroundColorOdd: bg2,
        attributeBackgroundColorEven: '#f7f9fb'
      }
    });
    mermaid.run({ querySelector: '.mermaid' });
  }

  // ---------- 接口分布 ----------
  var el = document.getElementById('chart-routes');
  if (!el || !window.echarts) return;

  var data = [
    ['资产中心', 27],
    ['IPAM 地址管理', 14],
    ['告警中心', 8],
    ['运维工具箱', 8],
    ['Zabbix 监控', 6],
    ['系统配置', 6],
    ['自动处置', 6],
    ['AI Agent', 6],
    ['认证', 5],
    ['AI 报告', 5],
    ['报表输出', 4],
    ['仪表盘', 3],
    ['日志查询', 3],
    ['其他', 4]
  ];

  var chart = echarts.init(el, null, { renderer: 'svg' });
  chart.setOption({
    animation: false,
    grid: { left: 108, right: 46, top: 12, bottom: 26 },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      appendToBody: true,
      formatter: function (p) {
        var it = p[0];
        return it.name + '：' + it.value + ' 个接口';
      }
    },
    xAxis: {
      type: 'value',
      name: '接口数',
      nameTextStyle: { color: muted, fontSize: 11 },
      axisLabel: { color: muted, fontSize: 11 },
      axisLine: { show: false },
      axisTick: { show: false },
      splitLine: { lineStyle: { color: rule, type: 'dashed' } }
    },
    yAxis: {
      type: 'category',
      inverse: true,
      data: data.map(function (d) { return d[0]; }),
      axisLabel: { color: ink, fontSize: 12 },
      axisLine: { lineStyle: { color: rule } },
      axisTick: { show: false }
    },
    series: [{
      type: 'bar',
      data: data.map(function (d, i) {
        return {
          value: d[1],
          itemStyle: {
            color: i < 3 ? accent : accent2,
            borderRadius: [0, 4, 4, 0]
          }
        };
      }),
      barWidth: 16,
      label: {
        show: true,
        position: 'right',
        color: muted,
        fontSize: 11,
        fontFamily: 'Geist Mono, monospace'
      }
    }]
  });
  window.addEventListener('resize', function () { chart.resize(); });
})();
