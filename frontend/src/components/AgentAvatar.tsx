import { useId } from 'react';
import type { FC } from 'react';

interface AgentAvatarProps {
  isActive?: boolean;
  isSpeaking?: boolean;
  size?: 'sm' | 'md' | 'lg';
}

/**
 * Faceted obsidian-forest shield orb avatar representing ProtocolShield AI across
 * both the persistent concierge launcher and interactive onboarding callouts.
 */
export const AgentAvatar: FC<AgentAvatarProps> = ({
  isActive = false,
  isSpeaking = false,
  size = 'lg',
}) => {
  const uid = useId().replace(/:/g, '');
  const bgGradId = `psCoreBg-${uid}`;
  const shieldGradId = `psShieldGrad-${uid}`;
  const sheenGradId = `psSheenGrad-${uid}`;
  const dim = size === 'sm' ? 'h-8 w-8' : size === 'md' ? 'h-10 w-10' : 'h-12 w-12';
  const statusRingClass = isActive
    ? 'border-terracotta-500 shadow-[0_0_16px_rgba(217,85,59,0.45)]'
    : isSpeaking
      ? 'border-amber-400 shadow-[0_0_14px_rgba(245,158,11,0.35)]'
      : 'border-emerald-400/60 shadow-md';

  return (
    <div className={`relative ${dim} shrink-0 flex items-center justify-center`}>
      {(isActive || isSpeaking) && (
        <span
          className={`absolute -inset-0.5 rounded-full animate-ping ${
            isActive ? 'bg-terracotta-500/35' : 'bg-amber-400/30'
          }`}
        />
      )}
      <svg
        viewBox="0 0 64 64"
        className={`${dim} rounded-full border ${statusRingClass} transition-all duration-300`}
        aria-hidden="true"
      >
        <defs>
          <radialGradient id={bgGradId} cx="35%" cy="30%" r="75%">
            <stop offset="0%" stopColor="#243B2E" />
            <stop offset="55%" stopColor="#132119" />
            <stop offset="100%" stopColor="#09100C" />
          </radialGradient>
          <linearGradient id={shieldGradId} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#355846" stopOpacity="0.95" />
            <stop offset="100%" stopColor="#172920" stopOpacity="0.95" />
          </linearGradient>
          <linearGradient id={sheenGradId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#FAF7F2" stopOpacity="0.32" />
            <stop offset="100%" stopColor="#FAF7F2" stopOpacity="0" />
          </linearGradient>
        </defs>

        {/* Obsidian forest orb */}
        <circle cx="32" cy="32" r="31" fill={`url(#${bgGradId})`} />

        {/* Calibrated CAD telemetry ring */}
        <circle
          cx="32"
          cy="32"
          r="25.5"
          fill="none"
          stroke={isActive ? '#E87356' : '#7BA68F'}
          strokeWidth="1.2"
          strokeOpacity={isActive ? '0.85' : '0.45'}
          strokeDasharray="16 6 4 6"
        />

        {/* Faceted ProtocolShield emblem */}
        <path
          d="M32 13.5L47.5 19.5V31.5C47.5 41.2 40.9 48.2 32 51.5C23.1 48.2 16.5 41.2 16.5 31.5V19.5L32 13.5Z"
          fill={`url(#${shieldGradId})`}
          stroke="#A6C4B3"
          strokeWidth="1.5"
          strokeLinejoin="round"
        />

        {/* Precision inner acoustic / clinical bars */}
        <rect
          x="23.5"
          y={isActive || isSpeaking ? '27' : '29'}
          width="2.6"
          height={isActive || isSpeaking ? '11' : '7'}
          rx="1.3"
          fill="#8BB8A0"
        />
        <rect
          x="27.6"
          y={isActive || isSpeaking ? '23' : '25.5'}
          width="2.6"
          height={isActive || isSpeaking ? '19' : '14'}
          rx="1.3"
          fill="#E4694D"
        />
        <rect
          x="30.7"
          y={isActive || isSpeaking ? '21' : '23.5'}
          width="2.6"
          height={isActive || isSpeaking ? '23' : '18'}
          rx="1.3"
          fill="#FAF7F2"
        />
        <rect
          x="33.8"
          y={isActive || isSpeaking ? '24' : '25.5'}
          width="2.6"
          height={isActive || isSpeaking ? '17' : '14'}
          rx="1.3"
          fill="#E4694D"
        />
        <rect
          x="37.9"
          y={isActive || isSpeaking ? '28' : '29'}
          width="2.6"
          height={isActive || isSpeaking ? '9' : '7'}
          rx="1.3"
          fill="#8BB8A0"
        />

        {/* Subtle beveled top glass arc */}
        <path
          d="M19 20.5L32 15.2L45 20.5"
          fill="none"
          stroke={`url(#${sheenGradId})`}
          strokeWidth="1.8"
          strokeLinecap="round"
        />
      </svg>
      <span
        className={`absolute -bottom-0.5 -right-0.5 h-3 w-3 rounded-full border-2 border-[#0F1A14] ${
          isActive ? 'bg-terracotta-500' : isSpeaking ? 'bg-amber-400' : 'bg-emerald-400'
        }`}
      />
    </div>
  );
};
