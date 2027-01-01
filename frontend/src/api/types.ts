// Short names for the contract's schemas. The schemas themselves are generated from
// docs/architecture/openapi.yaml into types.gen.ts (`pnpm gen:api`).
import type { components } from './types.gen';

type Schemas = components['schemas'];

export type Problem = Schemas['Problem'];
export type Profile = Schemas['Profile'];
export type PreferencesStatus = Schemas['PreferencesStatus'];
export type ProfileList = Schemas['ProfileList'];
export type ProfileCreate = Schemas['ProfileCreate'];
export type ProfileUpdate = Schemas['ProfileUpdate'];
export type PrivacyAnswer = Schemas['PrivacyAnswer'];
export type PrivacyChoice = Schemas['PrivacyChoice'];
export type Session = Schemas['Session'];
export type SessionList = Schemas['SessionList'];
export type Turn = Schemas['Turn'];
export type TurnList = Schemas['TurnList'];
export type Source = Schemas['Source'];
export type PracticeResult = Schemas['PracticeResult'];
export type PracticeHint = Schemas['PracticeHint'];
export type NextQuestions = Schemas['NextQuestions'];
export type PracticeHistory = Schemas['PracticeHistory'];
export type TurnCreate = Schemas['TurnCreate'];
export type TurnStartedEvent = Schemas['TurnStartedEvent'];
export type RetrievalCompletedEvent = Schemas['RetrievalCompletedEvent'];
export type AnswerDeltaEvent = Schemas['AnswerDeltaEvent'];
export type AnswerProvisionalEvent = Schemas['AnswerProvisionalEvent'];
export type AnswerRetractEvent = Schemas['AnswerRetractEvent'];
export type AnswerCompletedEvent = Schemas['AnswerCompletedEvent'];
export type SupportCard = Schemas['SupportCard'];
export type SupportCardEvent = Schemas['SupportCardEvent'];
export type PersonalDetailsEvent = Schemas['PersonalDetailsEvent'];
export type AnswerWithdrawnEvent = Schemas['AnswerWithdrawnEvent'];
export type SystemInfo = Schemas['SystemInfo'];
export type UpdateStatus = Schemas['UpdateStatus'];
export type LearnResult = Schemas['LearnResult'];
export type LearnedItem = Schemas['LearnedItem'];
