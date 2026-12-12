import React, { useEffect, useRef, useState } from 'react';
import { Animated, Easing, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { subscribeActivity } from '../api/client';
import { colors } from '../theme/tokens';

const SLOW_AFTER_MS = 8000;

/**
 * A thin sliding bar along the top whenever a request is in flight, plus a
 * "Slow connection" pill if it drags on (added 2026-12-12) — so a slow network
 * looks like "working", not "frozen". Never intercepts touches.
 */
export default function NetworkIndicator() {
  const insets = useSafeAreaInsets();
  const [busy, setBusy] = useState(false);
  const [slow, setSlow] = useState(false);
  const slide = useRef(new Animated.Value(0)).current;
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(
    () =>
      subscribeActivity((pending) => {
        const isBusy = pending > 0;
        setBusy(isBusy);
        if (isBusy) {
          if (!timer.current) timer.current = setTimeout(() => setSlow(true), SLOW_AFTER_MS);
        } else {
          if (timer.current) clearTimeout(timer.current);
          timer.current = null;
          setSlow(false);
        }
      }),
    [],
  );

  useEffect(() => {
    if (!busy) return;
    slide.setValue(0);
    const loop = Animated.loop(
      Animated.timing(slide, { toValue: 1, duration: 1100, easing: Easing.inOut(Easing.ease), useNativeDriver: true }),
    );
    loop.start();
    return () => loop.stop();
  }, [busy, slide]);

  if (!busy) return null;
  const translateX = slide.interpolate({ inputRange: [0, 1], outputRange: [-140, 420] });
  return (
    <View pointerEvents="none" style={[styles.wrap, { top: insets.top }]}>
      <View style={styles.track}>
        <Animated.View style={[styles.bar, { transform: [{ translateX }] }]} />
      </View>
      {slow ? (
        <View style={styles.pill}>
          <Text style={styles.pillText}>Slow connection — still working…</Text>
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { position: 'absolute', left: 0, right: 0, alignItems: 'center', zIndex: 1000 },
  track: { height: 3, width: '100%', overflow: 'hidden' },
  bar: { height: 3, width: 140, backgroundColor: colors.accent, borderRadius: 2 },
  pill: { marginTop: 6, backgroundColor: '#fff6e0', paddingHorizontal: 12, paddingVertical: 4, borderRadius: 12 },
  pillText: { fontSize: 12, color: '#7a5a00' },
});
