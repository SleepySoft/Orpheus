import React from 'react';
import { t as $t } from './i18n';

export default function SignalLegend({ flowMode, showControlLinks, driveDisplay = 'wires' }) {
  return (
    <div className="signal-legend" aria-label={$t("链路图例")}>
      <span className="legend-audio"><i />{$t("音频")}</span>
      {showControlLinks && <span className="legend-control"><i />{$t("控制")}</span>}
      {flowMode === 'task_sequence' && driveDisplay !== 'hidden'
        && <span className="legend-drive"><i />{driveDisplay === 'labels' ? $t('驱动（标签）') : $t('驱动（连线）')}</span>}
    </div>
  );
}
