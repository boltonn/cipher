"use client";

import { communityColor } from "@/features/graph/lib/build-overview-network";
import type { ReactNode } from "react";

/**
 * Small made-up example drawings for info buttons, where a picture says it faster than text.
 * Never drawn from the user's data. Colours: community palette + the annotation amber for
 * model output, lines in the muted foreground.
 */

const A = communityColor(0);
const B = communityColor(1);
const LINE = "currentColor";

function Figure({
  children,
  caption,
}: {
  children: ReactNode;
  caption: string;
}) {
  return (
    <figure className="text-muted-foreground">
      <svg
        viewBox="0 0 200 84"
        className="h-auto w-full"
        role="img"
        aria-label={caption}
      >
        {children}
      </svg>
      <figcaption className="mt-0.5 text-[11px] text-foreground/80">
        {caption}
      </figcaption>
    </figure>
  );
}

const Dot = ({
  x,
  y,
  color,
  r = 5,
  ring = false,
}: {
  x: number;
  y: number;
  color: string;
  r?: number;
  ring?: boolean;
}) => (
  <>
    {ring && (
      <circle
        cx={x}
        cy={y}
        r={r + 3}
        fill="none"
        className="stroke-annotation"
        strokeWidth={2}
      />
    )}
    <circle cx={x} cy={y} r={r} fill={color} />
  </>
);

const Line = ({
  x1,
  y1,
  x2,
  y2,
  w = 1,
  dashed = false,
}: {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  w?: number;
  dashed?: boolean;
}) => (
  <line
    x1={x1}
    y1={y1}
    x2={x2}
    y2={y2}
    stroke={LINE}
    strokeOpacity={0.55}
    strokeWidth={w}
    strokeDasharray={dashed ? "3 3" : undefined}
  />
);

const Label = ({
  x,
  y,
  children,
}: {
  x: number;
  y: number;
  children: ReactNode;
}) => (
  <text x={x} y={y} fontSize={8} fill="currentColor" textAnchor="middle">
    {children}
  </text>
);

/** Two communities: many lines inside each, one between them. */
export function CohesionFigure() {
  return (
    <Figure caption="Most lines stay inside each group: high cohesion.">
      {[
        [20, 25, 45, 55],
        [45, 55, 60, 22],
        [20, 25, 60, 22],
        [45, 55, 30, 70],
      ].map(([a, b, c, d], i) => (
        <Line key={`a${i}`} x1={a} y1={b} x2={c} y2={d} />
      ))}
      {[
        [140, 25, 165, 55],
        [165, 55, 180, 22],
        [140, 25, 180, 22],
        [165, 55, 150, 72],
      ].map(([a, b, c, d], i) => (
        <Line key={`b${i}`} x1={a} y1={b} x2={c} y2={d} />
      ))}
      <Line x1={60} y1={22} x2={140} y2={25} dashed />
      {[
        [20, 25],
        [45, 55],
        [60, 22],
        [30, 70],
      ].map(([x, y]) => (
        <Dot key={`${x}${y}`} x={x} y={y} color={A} />
      ))}
      {[
        [140, 25],
        [165, 55],
        [180, 22],
        [150, 72],
      ].map(([x, y]) => (
        <Dot key={`${x}${y}`} x={x} y={y} color={B} />
      ))}
    </Figure>
  );
}

/** One community; the thickest line inside it is its strongest tie. */
export function IntraTiesFigure() {
  return (
    <Figure caption="Ana and Ben email each other most inside the community.">
      <circle
        cx={100}
        cy={42}
        r={38}
        fill={A}
        fillOpacity={0.08}
        stroke={A}
        strokeOpacity={0.4}
      />
      <Line x1={75} y1={40} x2={125} y2={40} w={5} />
      <Line x1={75} y1={40} x2={100} y2={68} />
      <Line x1={125} y1={40} x2={100} y2={68} />
      <Line x1={100} y1={14} x2={75} y2={40} />
      <Dot x={75} y={40} color={A} r={6} />
      <Dot x={125} y={40} color={A} r={6} />
      <Dot x={100} y={68} color={A} />
      <Dot x={100} y={14} color={A} />
      <Label x={75} y={56}>
        Ana
      </Label>
      <Label x={125} y={56}>
        Ben
      </Label>
    </Figure>
  );
}

/** A member with lines into another community: an inter-community link. */
export function InterLinksFigure() {
  return (
    <Figure caption="Kim sits in one community but also emails the other.">
      <circle
        cx={50}
        cy={42}
        r={34}
        fill={A}
        fillOpacity={0.08}
        stroke={A}
        strokeOpacity={0.4}
      />
      <circle
        cx={155}
        cy={42}
        r={34}
        fill={B}
        fillOpacity={0.08}
        stroke={B}
        strokeOpacity={0.4}
      />
      <Line x1={35} y1={30} x2={75} y2={42} />
      <Line x1={35} y1={60} x2={75} y2={42} />
      <Line x1={75} y1={42} x2={140} y2={28} w={2} />
      <Line x1={75} y1={42} x2={145} y2={60} w={2} />
      <Dot x={35} y={30} color={A} />
      <Dot x={35} y={60} color={A} />
      <Dot x={75} y={42} color={A} r={6} />
      <Dot x={140} y={28} color={B} />
      <Dot x={145} y={60} color={B} />
      <Dot x={170} y={44} color={B} />
      <Label x={75} y={58}>
        Kim
      </Label>
    </Figure>
  );
}

/** One node on the only path between two groups. */
export function BridgingFigure() {
  return (
    <Figure caption="Every path between the groups goes through Lee: bridging near 1.">
      {[
        [20, 22],
        [20, 62],
        [45, 42],
      ].map(([x, y]) => (
        <Line key={`l${x}${y}`} x1={x} y1={y} x2={100} y2={42} />
      ))}
      {[
        [180, 22],
        [180, 62],
        [155, 42],
      ].map(([x, y]) => (
        <Line key={`r${x}${y}`} x1={x} y1={y} x2={100} y2={42} />
      ))}
      {[
        [20, 22],
        [20, 62],
        [45, 42],
      ].map(([x, y]) => (
        <Dot key={`a${x}${y}`} x={x} y={y} color={A} />
      ))}
      {[
        [180, 22],
        [180, 62],
        [155, 42],
      ].map(([x, y]) => (
        <Dot key={`b${x}${y}`} x={x} y={y} color={B} />
      ))}
      <Dot x={100} y={42} color={A} r={7} />
      <Label x={100} y={62}>
        Lee
      </Label>
    </Figure>
  );
}

/** Ordinary nodes trade a few emails; one sends to everyone and hears back from no one. */
export function OutlierFigure() {
  const targets = [
    [130, 12],
    [160, 20],
    [178, 42],
    [160, 64],
    [130, 72],
    [115, 42],
  ];
  return (
    <Figure caption="Max sends to many who never reply: unlike the rest, so a high outlier score.">
      <Line x1={20} y1={20} x2={45} y2={35} />
      <Line x1={45} y1={35} x2={25} y2={60} />
      <Line x1={25} y1={60} x2={60} y2={62} />
      {[
        [20, 20],
        [45, 35],
        [25, 60],
        [60, 62],
      ].map(([x, y]) => (
        <Dot key={`${x}${y}`} x={x} y={y} color={A} r={4} />
      ))}
      {targets.map(([x, y]) => (
        <Line key={`m${x}${y}`} x1={88} y1={42} x2={x} y2={y} />
      ))}
      {targets.map(([x, y]) => (
        <Dot key={`t${x}${y}`} x={x} y={y} color={B} r={4} />
      ))}
      <Dot x={88} y={42} color={B} r={6} ring />
      <Label x={88} y={62}>
        Max
      </Label>
    </Figure>
  );
}

/** One email to three people links the three of them. */
export function CopiedTogetherFigure() {
  return (
    <Figure caption="One email to Ana, Ben and Cy ties all three; a 3-person email counts more than a 200-person one.">
      <rect
        x={14}
        y={30}
        width={30}
        height={22}
        rx={3}
        fill="none"
        stroke={LINE}
        strokeOpacity={0.7}
      />
      <path
        d="M14 32 L29 43 L44 32"
        fill="none"
        stroke={LINE}
        strokeOpacity={0.7}
      />
      {[
        [120, 18],
        [170, 30],
        [140, 66],
      ].map(([x, y]) => (
        <Line key={`e${x}${y}`} x1={44} y1={41} x2={x} y2={y} dashed />
      ))}
      <Line x1={120} y1={18} x2={170} y2={30} w={2} />
      <Line x1={170} y1={30} x2={140} y2={66} w={2} />
      <Line x1={140} y1={66} x2={120} y2={18} w={2} />
      <Dot x={120} y={18} color={A} />
      <Dot x={170} y={30} color={A} />
      <Dot x={140} y={66} color={A} />
    </Figure>
  );
}

/** Two addresses with one owner drawn as that owner. */
export function ConsolidateFigure() {
  return (
    <Figure caption="ana@work and ana@home belong only to Ana, so they are drawn as Ana.">
      <Dot x={30} y={22} color={communityColor(3)} r={5} />
      <Dot x={30} y={62} color={communityColor(3)} r={5} />
      <Label x={30} y={12}>
        ana@work
      </Label>
      <Label x={30} y={78}>
        ana@home
      </Label>
      <path
        d="M70 42 H110"
        stroke={LINE}
        strokeOpacity={0.7}
        markerEnd="url(#arrow)"
      />
      <defs>
        <marker
          id="arrow"
          viewBox="0 0 6 6"
          refX="5"
          refY="3"
          markerWidth="6"
          markerHeight="6"
          orient="auto"
        >
          <path d="M0 0 L6 3 L0 6 z" fill={LINE} />
        </marker>
      </defs>
      <Dot x={150} y={42} color={A} r={8} />
      <Label x={150} y={64}>
        Ana
      </Label>
    </Figure>
  );
}

/** A node's email split across communities. */
export function AffinityFigure() {
  return (
    <Figure caption="60% of Kim's email goes to the blue community, so Kim sits there.">
      <rect
        x={20}
        y={24}
        width={160}
        height={10}
        rx={5}
        fill={LINE}
        fillOpacity={0.15}
      />
      <rect x={20} y={24} width={96} height={10} rx={5} fill={A} />
      <rect
        x={20}
        y={48}
        width={160}
        height={10}
        rx={5}
        fill={LINE}
        fillOpacity={0.15}
      />
      <rect x={20} y={48} width={64} height={10} rx={5} fill={B} />
      <Label x={190} y={33}>
        60%
      </Label>
      <Label x={190} y={57}>
        40%
      </Label>
    </Figure>
  );
}
