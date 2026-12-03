import type { NavigatorScreenParams } from '@react-navigation/native';

export type HomeStackParamList = {
  Dashboard: undefined;
  Settings: undefined;
};

export type PlayersStackParamList = {
  PlayersList: undefined;
  PlayerLedger: { playerId: number };
  PlayerPayout: { playerId: number };
};

export type DealsStackParamList = {
  DealsHome: undefined;
  DealPicker: { playerId: number };
  DealFixed: { playerId: number };
  DealTransfer: { playerId: number };
  DealProfitSplit: { playerId: number };
};

export type RootTabParamList = {
  HomeTab: NavigatorScreenParams<HomeStackParamList> | undefined;
  PayoutsTab: undefined;
  PlayersTab: NavigatorScreenParams<PlayersStackParamList> | undefined;
  LedgersTab: undefined;
  DealsTab: NavigatorScreenParams<DealsStackParamList> | undefined;
};
