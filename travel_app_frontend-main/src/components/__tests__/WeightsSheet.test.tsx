import { act, cleanup, fireEvent, render } from '@testing-library/react-native';
import React, { useState } from 'react';
import { WeightsSheet, WeightsSlidersPanel } from '@/components/WeightsSheet';
import i18n from '@/i18n';
import type { Weights } from '@/types';
import { DEFAULT_WEIGHTS, WEIGHT_KEYS } from '@/utils/weights';

jest.mock('@react-native-community/slider', () => {
  const React = require('react');
  const { View } = require('react-native');
  return function MockSlider(props: Record<string, unknown>) {
    return React.createElement(View, props);
  };
});

function PanelHarness({ initialWeights = DEFAULT_WEIGHTS }: { initialWeights?: Weights }) {
  const [weights, setWeights] = useState<Weights>(initialWeights);
  return <WeightsSlidersPanel weights={weights} onChange={setWeights} />;
}

describe('WeightsSheet & WeightsSlidersPanel', () => {
  beforeEach(async () => {
    await act(async () => {
      await i18n.changeLanguage('en');
    });
  });

  afterEach(async () => {
    await cleanup();
    jest.useRealTimers();
  });

  it('shows all six slider values as percentages summing to 100%', async () => {
    const { getByTestId } = await render(<PanelHarness />);

    expect(getByTestId('weights-total-pct').props.children).toBe('Total: 100%');
    expect(getByTestId('weight-pct-time').props.children.join('')).toBe('25%');
    expect(getByTestId('weight-pct-cost').props.children.join('')).toBe('20%');

    const sum = WEIGHT_KEYS.reduce((acc, key) => {
      const text = getByTestId(`weight-pct-${key}`).props.children.join('');
      return acc + Number(text.replace('%', ''));
    }, 0);
    expect(sum).toBe(100);
  });

  it('applies each Section 7 preset and preserves 100% total', async () => {
    const { getByTestId } = await render(<PanelHarness />);

    await fireEvent.press(getByTestId('preset-cheapest'));
    expect(getByTestId('weight-pct-cost').props.children.join('')).toBe('40%');
    expect(getByTestId('weights-total-pct').props.children).toBe('Total: 100%');

    await fireEvent.press(getByTestId('preset-fastest'));
    expect(getByTestId('weight-pct-time').props.children.join('')).toBe('40%');
    expect(getByTestId('weight-pct-on_time').props.children.join('')).toBe('25%');

    await fireEvent.press(getByTestId('preset-most_comfortable'));
    expect(getByTestId('weight-pct-crowd').props.children.join('')).toBe('35%');
    expect(getByTestId('weight-pct-walk').props.children.join('')).toBe('20%');

    await fireEvent.press(getByTestId('preset-safest'));
    expect(getByTestId('weight-pct-safety').props.children.join('')).toBe('40%');
  });

  it('scales remaining weights when one slider moves so total stays 100%', async () => {
    const { getByTestId } = await render(<PanelHarness />);

    await fireEvent(getByTestId('weight-slider-time'), 'valueChange', 0.55);
    expect(getByTestId('weight-pct-time').props.children.join('')).toBe('55%');
    expect(getByTestId('weights-total-pct').props.children).toBe('Total: 100%');

    await fireEvent.press(getByTestId('weight-inc-cost'));
    expect(getByTestId('weights-total-pct').props.children).toBe('Total: 100%');
  });

  it('renders Hindi and Marathi labels via i18n', async () => {
    await act(async () => {
      await i18n.changeLanguage('mr');
    });
    const mrRender = await render(<PanelHarness />);
    expect(mrRender.getByText('सर्वात स्वस्त')).toBeTruthy();
    await cleanup();

    await act(async () => {
      await i18n.changeLanguage('hi');
    });
    const hiRender = await render(<PanelHarness />);
    expect(hiRender.getByText('सबसे सस्ता')).toBeTruthy();
  });

  it('calls onApply and onClose when Done is pressed in WeightsSheet', async () => {
    jest.useFakeTimers();
    const onApply = jest.fn();
    const onClose = jest.fn();
    const onChange = jest.fn();

    const { getByTestId } = await render(
      <WeightsSheet
        visible
        weights={DEFAULT_WEIGHTS}
        onChange={onChange}
        onApply={onApply}
        onClose={onClose}
      />
    );

    await fireEvent.press(getByTestId('weights-sheet-done'));
    expect(onApply).toHaveBeenCalledWith(DEFAULT_WEIGHTS);
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
