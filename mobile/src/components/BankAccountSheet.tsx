import React, { useEffect, useMemo, useState } from 'react';
import { ActivityIndicator, Alert, Pressable, StyleSheet, Text, View } from 'react-native';
import Badge from './Badge';
import Sheet from './Sheet';
import { Banner, Field, LinkButton, PrimaryButton, TextField } from './ui';
import { api } from '../api/client';
import { readApiError } from '../api/errors';
import { colors, radii, spacing } from '../theme/tokens';
import type { Bank, Player } from '../types/api';

/**
 * Manage a player's receiving bank accounts — port of PlayerBankAccountModal.vue
 * + BankAccountFields.vue. Pick a bank by name (its Paystack code rides along
 * invisibly), type the 10-digit number, and Paystack resolves the account name
 * to confirm with the player. The first account added becomes the default.
 */
const MAX_MATCHES = 6;

export default function BankAccountSheet({
  visible,
  player,
  onClose,
  onChanged,
}: {
  visible: boolean;
  player: Player | null;
  onClose: () => void;
  /** Called after an account is added or a default is changed, so the caller can reload the player. */
  onChanged: () => void;
}) {
  const [banks, setBanks] = useState<Bank[]>([]);
  const [banksLoading, setBanksLoading] = useState(false);
  const [banksError, setBanksError] = useState<string | null>(null);

  const [query, setQuery] = useState('');
  const [bank, setBank] = useState<Bank | null>(null);
  const [accountNumber, setAccountNumber] = useState('');
  const [resolving, setResolving] = useState(false);
  const [resolvedName, setResolvedName] = useState('');
  const [resolveError, setResolveError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Reset the form each time the sheet opens, and load the bank list once.
  useEffect(() => {
    if (!visible) return;
    setQuery('');
    setBank(null);
    setAccountNumber('');
    setResolvedName('');
    setResolveError(null);
    setError(null);
    if (banks.length) return;
    let cancelled = false;
    setBanksLoading(true);
    setBanksError(null);
    api
      .get<Bank[]>('/payments/banks/')
      .then((data) => {
        if (cancelled) return;
        setBanks(
          data
            .filter((b) => b.active && b.currency === 'NGN' && b.country === 'Nigeria')
            .sort((a, b) => a.name.localeCompare(b.name)),
        );
      })
      .catch(() => !cancelled && setBanksError('Could not load the bank list.'))
      .finally(() => !cancelled && setBanksLoading(false));
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visible]);

  // Resolve the account name once a bank is chosen and 10 digits are typed (debounced).
  useEffect(() => {
    setResolvedName('');
    setResolveError(null);
    if (!bank || accountNumber.length !== 10) return;
    let cancelled = false;
    const timer = setTimeout(async () => {
      setResolving(true);
      try {
        const data = await api.get<{ account_name: string }>('/payments/resolve-account/', {
          account_number: accountNumber,
          bank_code: bank.code,
        });
        if (!cancelled) setResolvedName(data.account_name);
      } catch (err) {
        if (!cancelled) setResolveError(readApiError(err, 'Could not verify this account — check the number and bank.').message);
      } finally {
        if (!cancelled) setResolving(false);
      }
    }, 350);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [bank, accountNumber]);

  const matches = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q || bank) return [];
    return banks.filter((b) => b.name.toLowerCase().includes(q)).slice(0, MAX_MATCHES);
  }, [banks, query, bank]);

  const existing = player?.bank_accounts ?? [];
  const canSave = !!bank && accountNumber.length === 10 && !submitting;

  async function save() {
    if (!player || !bank || !canSave) return;
    setSubmitting(true);
    setError(null);
    try {
      await api.post(`/players/${player.id}/bank-accounts/`, {
        bank_name: bank.name,
        bank_code: bank.code,
        account_number: accountNumber,
        // Prefer the Paystack-resolved name; fall back to the player's own name.
        account_name: resolvedName || player.display_name,
        is_default: existing.length === 0,
      });
      onChanged();
      onClose();
    } catch (err) {
      setError(readApiError(err, 'Could not add bank account.').message);
    } finally {
      setSubmitting(false);
    }
  }

  async function setDefault(id: number) {
    if (!player) return;
    try {
      await api.patch(`/players/${player.id}/bank-accounts/${id}/`, { is_default: true });
      onChanged();
    } catch {
      Alert.alert('Could not set default', 'Could not set this as the default bank account.');
    }
  }

  return (
    <Sheet
      visible={visible}
      title={existing.length ? 'Bank accounts' : 'Add a bank account'}
      subtitle={player ? `${player.display_name}${existing.length ? '' : ' — no bank account on file'}` : undefined}
      busy={submitting}
      onClose={onClose}
    >
      {existing.map((b) => (
        <View key={b.id} style={styles.existing}>
          <View style={{ flex: 1 }}>
            <Text style={styles.bankName}>
              {b.bank_name} · {b.account_number}
            </Text>
            <Text style={styles.bankSub}>{b.account_name}</Text>
          </View>
          {b.is_default ? <Badge label="DEFAULT" tone="success" /> : <LinkButton title="Set default" onPress={() => setDefault(b.id)} />}
        </View>
      ))}

      {existing.length ? <Text style={styles.addHeading}>Add another</Text> : null}

      <Field label="Bank">
        <TextField
          value={query}
          onChangeText={(v) => {
            setQuery(v);
            if (bank) setBank(null); // typing invalidates a previous pick
          }}
          placeholder={banksLoading ? 'Loading banks…' : 'Type to search…'}
          autoCapitalize="words"
        />
        {banksLoading ? <ActivityIndicator color={colors.accent} style={{ marginTop: spacing.sm }} /> : null}
        {matches.length ? (
          <View style={styles.matches}>
            {matches.map((b) => (
              <Pressable
                key={b.code}
                style={styles.match}
                onPress={() => {
                  setBank(b);
                  setQuery(b.name);
                }}
              >
                <Text style={styles.matchText}>{b.name}</Text>
              </Pressable>
            ))}
          </View>
        ) : query.trim() && !bank && !banksLoading && banks.length ? (
          <Text style={styles.noMatch}>No matching banks</Text>
        ) : null}
      </Field>
      {banksError ? <Banner tone="danger">{banksError}</Banner> : null}

      <Field label="Account number">
        <TextField
          value={accountNumber}
          onChangeText={(v) => setAccountNumber(v.replace(/\D/g, '').slice(0, 10))}
          placeholder="10-digit account number"
          keyboardType="number-pad"
        />
      </Field>

      {resolving ? <Text style={styles.status}>Checking account…</Text> : null}
      {resolvedName ? (
        <Text style={[styles.status, styles.statusOk]}>
          ✓ {resolvedName} <Text style={styles.statusHint}>— confirm this with the player</Text>
        </Text>
      ) : null}
      {resolveError ? <Text style={[styles.status, styles.statusErr]}>{resolveError}</Text> : null}
      {error ? <Banner tone="danger">{error}</Banner> : null}

      <PrimaryButton title="Save bank account" onPress={save} disabled={!canSave} loading={submitting} />
    </Sheet>
  );
}

const styles = StyleSheet.create({
  existing: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
    paddingVertical: spacing.md,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
  },
  bankName: { fontSize: 13.5, fontWeight: '600', color: colors.textPrimary },
  bankSub: { fontSize: 11.5, color: colors.textSecondary, marginTop: 2 },
  addHeading: { fontSize: 13, fontWeight: '700', color: colors.textPrimary, marginTop: spacing.lg, marginBottom: spacing.md },
  matches: {
    marginTop: spacing.sm,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.sm,
    backgroundColor: colors.surface,
  },
  match: { paddingVertical: spacing.md, paddingHorizontal: spacing.md, borderBottomWidth: 1, borderBottomColor: colors.border },
  matchText: { fontSize: 13.5, color: colors.textPrimary },
  noMatch: { fontSize: 13, color: colors.textSecondary, marginTop: spacing.sm },
  status: {
    fontSize: 12.5,
    color: colors.textSecondary,
    borderRadius: radii.sm,
    padding: spacing.md,
    marginBottom: spacing.lg,
    backgroundColor: colors.bg,
  },
  statusOk: { color: colors.successText, backgroundColor: colors.successBg, fontWeight: '600' },
  statusHint: { fontWeight: '400', color: colors.textSecondary },
  statusErr: { color: colors.dangerText, backgroundColor: colors.dangerBg },
});
