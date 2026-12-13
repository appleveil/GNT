import React, { useRef, useState } from 'react';
import { ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useAuth } from '../auth/AuthContext';
import { API_BASE_URL, APP_NAME } from '../config';
import { Banner, Field, KeyboardAvoidingScreen, PrimaryButton, Screen, TextField } from '../components/ui';
import { colors, spacing } from '../theme/tokens';

export default function LoginScreen() {
  const { login } = useAuth();
  const insets = useSafeAreaInsets();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const submittingRef = useRef(false);

  const valid = username.trim().length > 0 && password.length > 0;

  async function submit() {
    if (!valid || submittingRef.current) return;
    submittingRef.current = true;
    setSubmitting(true);
    setError(null);
    const result = await login(username, password);
    if (!result.ok) setError(result.error);
    submittingRef.current = false;
    setSubmitting(false);
  }

  return (
    <Screen>
      <KeyboardAvoidingScreen>
        <ScrollView
          contentContainerStyle={[styles.content, { paddingTop: insets.top + 64, paddingBottom: insets.bottom + spacing.xl }]}
          keyboardShouldPersistTaps="handled"
        >
          <Text style={styles.title}>{APP_NAME}</Text>
          <Text style={styles.subtitle}>Sign in with your Owner account.</Text>

          {!API_BASE_URL ? (
            <Banner tone="danger">This build has no server address (EXPO_PUBLIC_API_URL is not set).</Banner>
          ) : null}
          {error ? <Banner tone="danger">{error}</Banner> : null}

          <View style={{ marginTop: spacing.lg }}>
            <Field label="Username">
              <TextField
                value={username}
                onChangeText={setUsername}
                autoCapitalize="none"
                textContentType="username"
                autoComplete="username"
                returnKeyType="next"
              />
            </Field>
            <Field label="Password">
              <TextField
                value={password}
                onChangeText={setPassword}
                secureTextEntry
                autoCapitalize="none"
                textContentType="password"
                autoComplete="password"
                returnKeyType="go"
                onSubmitEditing={submit}
              />
            </Field>
            <PrimaryButton title="Sign in" onPress={submit} disabled={!valid || !API_BASE_URL} loading={submitting} />
          </View>
        </ScrollView>
      </KeyboardAvoidingScreen>
    </Screen>
  );
}

const styles = StyleSheet.create({
  content: { paddingHorizontal: spacing.xl },
  title: { fontSize: 28, fontWeight: '700', color: colors.textPrimary },
  subtitle: { fontSize: 14.5, color: colors.textSecondary, marginTop: spacing.sm, marginBottom: spacing.lg },
});
