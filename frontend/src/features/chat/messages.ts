// Text the chat screen shows or reads aloud to a screen reader.
export const chatMessages = {
  newChat: 'New Chat',
  sidebar: {
    label: 'Chats and profile',
    recentChats: 'Recent chats',
    empty: 'Your chats will show up here.',
    switchProfile: 'Switch',
    untitled: 'New chat',
  },
  conversation: 'Conversation',
  empty: {
    title: 'What do you want to understand today?',
    intro: (book: string) =>
      `Ask anything from your ${book} textbook. I'll answer from the book and show you where to read more.`,
  },
  composer: {
    label: 'Type your question',
    send: 'Send',
    stop: 'Stop',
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
