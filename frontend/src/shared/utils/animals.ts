import art from './avatars.json';

// One drawn part of an avatar, in the 120 × 120 rig (MOTION.md 4.1).
export type Part = { d: string; fill: string; stroke?: string; strokeWidth?: number };

// A profile avatar. The drawing comes from docs/motion/avatars.json; its
// colours are drawing colours, not UI tokens.
export type Animal = {
  id: string;
  name: string;
  body: string;
  tint: string;
  eye: string;
  glint: string;
  mouthColor: string;
  // Empty for animals with a beak or trunk: they have no mouth.
  mouth: string;
  grin: string;
  behindBody: Part[];
  underEyes: Part[];
  overEyes: Part[];
  emoji?: string;
};

export const rig = { viewBox: art.viewBox, body: art.bodyPath, eyes: art.eyes };

export const animals = art.animals as Animal[];

// Older profiles can contain an avatar that is no longer available.
// Keep those profiles usable by falling back to the first animal.
export const animalOf = (id: string): Animal => animals.find((animal) => animal.id === id) ?? animals[0]!;
