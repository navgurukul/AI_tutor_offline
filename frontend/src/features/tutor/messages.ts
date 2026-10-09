// Text the tutor screen shows or reads aloud to a screen reader.
export const tutorMessages = {
  newChat: 'New chat',
  conversation: 'Conversation',
  empty: {
    title: 'What would you like to learn?',
    intro: (book: string) =>
      `Ask anything from your ${book} textbook. I'll answer from the book and show you where to read more.`,
    tipOwnWords: "Ask in your own words. You don't need the exact textbook terms.",
    tipFollowUp: "Not clear yet? Ask a follow-up and I'll explain more.",
    tipPages: 'Check the pages I point to, to read more in your book.',
  },
  composer: {
    label: 'Your question',
    placeholder: 'Ask a question from your textbook…',
    send: 'Send',
    stop: 'Stop',
    hint: 'Press Enter to send · Shift + Enter for a new line',
  },
  youAsked: 'You asked: ',
  answer: 'Answer',
  thinking: 'Thinking…',
  notes: {
    notInTextbooks: "I couldn't find this in your textbooks.",
    stopped: 'You stopped this answer.',
    failed: "This answer couldn't be finished.",
  },
  sources: {
    title: 'From your textbook',
    studentBook: 'Your book',
    pages: (start: number, end: number) => (start === end ? `p. ${start}` : `pp. ${start}–${end}`),
  },
};
