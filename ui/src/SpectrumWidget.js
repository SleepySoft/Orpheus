import React from 'react';
import Plot from './plot/Plot';
import { useMonitorField } from './monitorSession';
import { t as $t } from './i18n';
import {
  DEFAULT_DB_DOMAIN, FIXED_DB_DOMAINS, advanceAutoRange, formatSpectrumDb,
  formatSpectrumFrequency, spectrumSnapshot, spectrumView,
} from './spectrumView';
import './SpectrumWidget.css';

const ranges = ['250', '500', '1000', '2000', 'full'];
const labelRange = range => range === 'full' ? $t('全频') : formatSpectrumFrequency(Number(range));

const EMPTY = { domain: null, quietFrames: 0 };

// 仅显示 probe_spectrum 已发布的通道 0 幅度。独立窗口本地显示设置不改图或调音参数。
export default function SpectrumWidget({ data, large = false, monitor, active = true }) {
  const [range, setRange] = useMonitorField(monitor, 'spectrum.range', '500');
  const [scale, setScale] = useMonitorField(monitor, 'spectrum.scale', 'linear');
  const [mode, setMode] = useMonitorField(monitor, 'spectrum.mode', 'auto');
  const [pausedSnapshot, setPausedSnapshot] = useMonitorField(monitor, 'spectrum.pausedSnapshot', null);
  const [auto, setAuto] = useMonitorField(monitor, 'spectrum.auto', EMPTY);
  const liveSnapshot = spectrumSnapshot(data);
  const snapshot = pausedSnapshot || liveSnapshot;
  const { ceiling, fftSize, sampleRate, nativeSpacing, spacing, values, malformed } = snapshot;
  const view = React.useMemo(
    // snapshot 字段构成真实数值帧；无关节点渲染不重复推进迟滞计数。
    () => spectrumView({ values, spacing, ceiling, malformed }, range, scale),
    [values, spacing, ceiling, malformed, range, scale],
  );
  React.useEffect(() => {
    if (active) setAuto(previous => advanceAutoRange(previous, view.peak?.db));
  }, [view, active, setAuto]);
  const yDomain = mode === 'auto' ? auto.domain || DEFAULT_DB_DOMAIN : FIXED_DB_DOMAINS[mode];
  const missing = !values || values.length === 0;
  const emptyText = malformed ? $t('频谱数据长度不符')
    : missing ? $t('运行后显示频谱')
      : view.invalidCount && !view.zeroCount ? $t('当前频段数据无效')
        : view.invalidCount ? $t('当前频段无正幅度（部分数据无效）')
          : $t('当前频段谱点均为 0');
  const series = view.peak ? [{
    id: 'amplitude-spectrum', label: $t('通道 1'), type: 'bars',
    x: view.x, y: view.y, color: '#4fc3f0', fillColor: '#4fc3f0',
  }] : [];
  const peak = view.peak;
  const peakPosition = !peak ? '—' : peak.index === 0 ? 'DC' : view.frequencyKnown
    ? formatSpectrumFrequency(peak.position) : '#' + peak.index;
  const peakText = peak ? peakPosition + ' · ' + formatSpectrumDb(peak.db)
    : view.zeroCount > 0 && !view.invalidCount ? '−∞ dB' : '—';
  const rateText = sampleRate ? formatSpectrumFrequency(sampleRate) : $t('采样率待解析');
  const resolutionText = nativeSpacing ? 'Δf ' + formatSpectrumFrequency(nativeSpacing) : 'Δf —';
  const below = view.y.filter(v => Number.isFinite(v) && v < yDomain[0]).length;
  const above = view.y.filter(v => Number.isFinite(v) && v > yDomain[1]).length;
  const control = event => event.stopPropagation();
  const pause = () => setPausedSnapshot(current => current ? null
    : { ...liveSnapshot, values: liveSnapshot.values ? Array.from(liveSnapshot.values) : null });
  return (
    <div className={'probe-body spectrum-widget' + (large ? ' spectrum-widget-large' : '')}>
      <div className="spectrum-toolbar nodrag nopan nowheel" onClick={control} onDoubleClick={control} onKeyDown={control}>
        <select aria-label={$t('频率范围')} title={$t('频率范围')} value={view.frequencyKnown ? range : 'index'}
          disabled={!view.frequencyKnown} onChange={event => setRange(event.target.value)}>
          {!view.frequencyKnown && <option value="index">{$t('点编号')}</option>}
          {ranges.map(item => <option key={item} value={item}>{labelRange(item)}</option>)}
        </select>
        <select aria-label={$t('频率坐标')} title={$t('频率坐标')} value={scale}
          disabled={!view.frequencyKnown} onChange={event => setScale(event.target.value)}>
          <option value="linear">{$t('线性')}</option><option value="log">{$t('对数')}</option>
        </select>
        <select aria-label={$t('幅度量程')} title={$t('幅度量程')} value={mode}
          onChange={event => setMode(event.target.value)}>
          <option value="auto">{$t('自动 dB')}</option>
          <option value="compare">−120…0</option>
          <option value="deep">−240…0</option>
        </select>
        <button type="button" className="spectrum-pause" title={pausedSnapshot ? $t('继续实时更新') : $t('暂停频谱')}
          aria-label={pausedSnapshot ? $t('继续实时更新') : $t('暂停频谱')} aria-pressed={!!pausedSnapshot}
          onClick={pause}>{pausedSnapshot ? '▶' : 'Ⅱ'}</button>
      </div>
      <div className="spectrum-summary" title={$t('已发布的当前频段最大谱点；并非连续频率内插估计。')}>
        <span className="spectrum-channel">CH 1</span>
        <strong className="spectrum-peak">{$t('峰值')} {peakText}</strong>
        {!large && (below > 0 || above > 0 || view.invalidCount > 0) && <small className="spectrum-clipped"
          title={$t('范围外：下方 {0} 点，上方 {1} 点；无效 {2} 点。', [below, above, view.invalidCount])}>
          {below > 0 ? '↓' + below + ' ' : ''}{above > 0 ? '↑' + above + ' ' : ''}{view.invalidCount ? '!' + view.invalidCount : ''}</small>}
      </div>
      <Plot
        variant={large ? 'panel' : 'node'}
        x={{ label: large ? (view.frequencyKnown ? $t('频率') : $t('发布点编号')) : undefined,
          unit: view.frequencyKnown ? 'Hz' : '', scale: view.scale, domain: view.domain }}
        y={{ label: large ? $t('幅度') : undefined, unit: 'dB re 1', domain: yDomain,
          scale: 'linear' }}
        series={series} crosshair={large} emptyText={emptyText}
      />
      <div className="spectrum-meta" title={$t('幅度为 20 log10(2|FFT|/N)，Hann 窗未做相干增益补偿；不是功率谱密度，也不是校准的 dBFS。')}>
        <span>Fs {rateText} · N {fftSize ?? '—'} · {resolutionText}</span>
        <span>dB re 1 · DC {formatSpectrumDb(view.dc)}</span>
      </div>
      {(below > 0 || above > 0 || view.invalidCount > 0) && large &&
        <div className="spectrum-notice">{$t('范围外：下方 {0} 点，上方 {1} 点；无效 {2} 点。', [below, above, view.invalidCount])}</div>}
      {large && <div className="spectrum-details">
        <span>{$t('单通道显示（原始通道 0），Hann 窗，未补偿幅度；0 值为 −∞ dB（也可能尚未积满首窗）。')}</span>
        <span>{view.frequencyKnown
          ? $t('最高发布频率 {0}，发布点间距 {1}（非 FFT 分辨率）。', [formatSpectrumFrequency(ceiling), formatSpectrumFrequency(spacing)])
          : $t('无法解析实际输入采样率；横轴仅显示发布点编号。')}</span>
        {view.scale === 'log' && <span>{$t('对数频率轴不包含 DC，DC 单独列出。')}</span>}
      </div>}
    </div>
  );
}
