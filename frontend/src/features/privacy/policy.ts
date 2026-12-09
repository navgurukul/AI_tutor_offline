import policyText from './policy.md?raw';

/**
 * The privacy policy the app shows, bundled so it reads offline.
 *
 * Change POLICY_VERSION whenever the policy's meaning changes: every profile whose saved answer
 * names another version sees the "Before we start" points again before its next chat. Keep it in
 * step with the "Version" line at the top of policy.md.
 */
export const POLICY_VERSION = '2026-11-25-draft';

export const POLICY_TEXT = policyText;

/** The points on the "Before we start" screen: the policy in a sentence or two each. */
export const POLICY_POINTS: { title: string; body: string }[] = [
  {
    title: 'Your chats stay on this laptop',
    body: 'Your profile, your chats and what you tell me about yourself are kept here, not sent to NavGurukul. Your voice never leaves the laptop.',
  },
  {
    title: 'Even better answers when you’re online',
    body: 'When this laptop is connected, I can ask DeepSeek, a bigger AI helper, to explain things in more depth. I share only your question and our recent messages, never your profile name, and I take out phone numbers, emails and names first. DeepSeek’s computers are in China.',
  },
  {
    title: 'Others can read this laptop',
    body: 'Profiles have no password, so anyone using this laptop can open your chats. Please don’t write your full name, school, address or phone number.',
  },
  {
    title: 'You stay in charge',
    body: 'You can skip the personal questions, change what I remember, and delete your profile at any time from the Account & Privacy page.',
  },
];

/** The choice under the points, in the same words wherever they are shown: as a profile is made
 * and on "Before we start" (both through PrivacyChoices). Made with one tap. */
export const PERSONAL_QUESTIONS = {
  prompt: 'What would you like to do?',
  agree: 'I’m In',
  skip: 'Let Me Explore First',
  note: 'Exploring first? You can ask me anything, and tell me about yourself later from Account & Privacy.',
} as const;

/** True when this answer is missing or for an older policy: the points are shown again. */
export function needsPrivacyAnswer(privacy: { version: string } | null | undefined): boolean {
  return privacy?.version !== POLICY_VERSION;
}
