import type { NavigatorScreenParams } from '@react-navigation/native';

export type HomeStackParamList = {
  Dashboard: undefined;
  Settings: undefined;
  ActivityLog: undefined;
};

/**
 * The deal screens (picker → Fixed / Transfer / Stake & Profit Split) are registered
 * in BOTH the Players and the Deals stacks, so each tab has its own independent
 * back stack: opening a deal from Players returns to Players, from Deals to Deals.
 */
export type DealFlowParamList = {
  DealPicker: { playerId: number };
  DealFixed: { playerId: number };
  DealTransfer: { playerId: number };
  DealProfitSplit: { playerId: number };
};

export type PlayersStackParamList = DealFlowParamList & {
  PlayersList: undefined;
  PlayerLedger: { playerId: number };
  PlayerPayout: { playerId: number };
};

export type DealsStackParamList = DealFlowParamList & {
  DealsHome: undefined;
};

export type LedgersStackParamList = {
  LedgersHome: undefined;
  GameDays: undefined;
  GameDayDetail: { gameDayId: number; number: number };
  GameDayPlayer: { gameDayId: number; playerId: number; name: string; code: string };
  OffTable: undefined;
  DealsLedger: undefined;
  DealsLedgerDay: { gameDayId: number; number: number };
  MainAccount: undefined;
};

export type RootTabParamList = {
  HomeTab: NavigatorScreenParams<HomeStackParamList> | undefined;
  PayoutsTab: undefined;
  PlayersTab: NavigatorScreenParams<PlayersStackParamList> | undefined;
  LedgersTab: NavigatorScreenParams<LedgersStackParamList> | undefined;
  DealsTab: NavigatorScreenParams<DealsStackParamList> | undefined;
};
