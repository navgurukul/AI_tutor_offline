// Text shared across the app: shared components, api/ and app/. A feature keeps its own text
// in features/<name>/messages.ts.
export const messages = {
  common: {
    appName: 'AI Tutor',
    dismiss: 'Dismiss',
  },
  profile: {
    // Students can't choose a class or subject yet (see app/App.tsx).
    defaultName: 'Class 10 Science',
  },
  // Problems the UI makes up itself; the API's own problems arrive already written (03 §5).
  errors: {
    unreachable: {
      title: "Can't reach the tutor",
      detail: "The tutor isn't responding.",
      hint: 'Make sure the AI Tutor app is running, then try again.',
    },
    internal: {
      title: 'Something went wrong',
      detail: 'Something went wrong.',
      hint: 'Please try again.',
    },
    streamCut: {
      title: 'The answer stopped',
      detail: 'The answer stopped before it was finished.',
      hint: 'Please ask again.',
    },
  },
};
