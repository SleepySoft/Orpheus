import React, { useMemo } from 'react';
import { useViewport } from 'reactflow';
import { alterGroupScreenBounds, alterGroups } from './graphUtils';
import { t as $t } from './i18n';

export default function AlterGroupOverlay({ nodes }) {
  const viewport = useViewport();
  const groups = useMemo(
    () => alterGroups(nodes).map((members) => ({
      members,
      bounds: alterGroupScreenBounds(nodes, members, viewport),
    })).filter((group) => group.bounds),
    [nodes, viewport]
  );

  if (!groups.length) return null;

  return (
    <div className="alter-group-overlay" aria-hidden="true">
      {groups.map(({ members, bounds }) => (
        <div
          key={members.join('|')}
          className="alter-group-frame"
          style={bounds}
          title={$t("相互替代：{0}", [members.join(' / ')])}
        >
          <span>{$t("平台替代 ·")} {members.length} {$t("选 1")}</span>
        </div>
      ))}
    </div>
  );
}
