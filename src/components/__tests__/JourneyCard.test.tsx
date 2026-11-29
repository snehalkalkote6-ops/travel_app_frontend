import { act, cleanup, fireEvent, render } from '@testing-library/react-native';
import React from 'react';
import { FlatList } from 'react-native';
import { JourneyCard } from '@/components/JourneyCard';
import i18n from '@/i18n';
import type { CrowdLevel, Recommendation } from '@/types';
import planOkFixture from '../../../mocks/fixtures/plan_ok.json';

function makeRecommendation(
  rank: number,
  crowdLevel: CrowdLevel,
  costIsEstimate: boolean,
  routeShortName = '125'
): Recommendation {
  const base = planOkFixture.recommendations[0] as Recommendation;
  return {
    ...base,
    rank,
    journey: {
      ...base.journey,
      journey_id: `j_perf_${rank}`,
      legs: base.journey.legs.map((leg) =>
        leg.mode === 'bus' ? { ...leg, route_short_name: routeShortName } : leg
      ),
    },
    metrics: {
      ...base.metrics,
      crowd_level: crowdLevel,
      cost_is_estimate: costIsEstimate,
    },
  };
}

describe('JourneyCard component', () => {
  beforeEach(async () => {
    await act(async () => {
      await i18n.changeLanguage('en');
    });
  });

  afterEach(async () => {
    await cleanup();
  });

  it.each<CrowdLevel>(['Low', 'Medium', 'High'])(
    'renders crowd level %s with icon and text',
    async (level) => {
      const rec = makeRecommendation(1, level, false);
      const { getByTestId, getByText } = await render(
        <JourneyCard recommendation={rec} warnings={[]} />
      );
      expect(getByTestId(`crowd-badge-${level}`)).toBeTruthy();
      expect(getByText(level)).toBeTruthy();
    }
  );

  it('shows tilde and Estimate tags when estimate flags are present, and hides them when absent (except safety)', async () => {
    const withEstimates = makeRecommendation(1, 'Medium', true);
    const estView = await render(
      <JourneyCard
        recommendation={withEstimates}
        warnings={['crowd_is_estimate', 'delay_is_estimate', 'fare_is_estimate']}
      />
    );
    expect(estView.getByTestId('journey-cost-j_perf_1').props.children).toBe('~Rs 45');
    expect(estView.getByTestId('crowd-estimate-tag')).toBeTruthy();
    expect(estView.getByTestId('time-estimate-tag')).toBeTruthy();
    expect(estView.getByTestId('fare-estimate-tag')).toBeTruthy();
    expect(estView.getByTestId('safety-estimate-tag')).toBeTruthy();
    await cleanup();

    const withoutEstimates = makeRecommendation(2, 'Low', false);
    const cleanView = await render(
      <JourneyCard recommendation={withoutEstimates} warnings={[]} />
    );
    expect(cleanView.getByTestId('journey-cost-j_perf_2').props.children).toBe('Rs 45');
    expect(cleanView.queryByTestId('crowd-estimate-tag')).toBeNull();
    expect(cleanView.queryByTestId('time-estimate-tag')).toBeNull();
    expect(cleanView.queryByTestId('fare-estimate-tag')).toBeNull();
    // Safety always carries an Estimate tag per Section 6
    expect(cleanView.getByTestId('safety-estimate-tag')).toBeTruthy();
  });

  it('hides p_on_time and shows Leave by when showPOnTime is false', async () => {
    const rec = makeRecommendation(1, 'Low', false);
    const { queryByTestId, getByTestId } = await render(
      <JourneyCard
        recommendation={rec}
        showPOnTime={false}
        latestSafeDeparture="2026-11-26T08:10:00+05:30"
      />
    );
    expect(queryByTestId('on-time-metric')).toBeNull();
    expect(getByTestId('leave-by-fallback')).toBeTruthy();
  });

  it('renders long Marathi text cleanly', async () => {
    await act(async () => {
      await i18n.changeLanguage('mr');
    });
    const longMarathi = makeRecommendation(
      1,
      'High',
      true,
      'दगडूशेठ हलवाई गणपती - स्वारगेट - शिवाजीनगर जलद बस सेवा १२५'
    );
    const { getByText } = await render(
      <JourneyCard recommendation={longMarathi} warnings={['crowd_is_estimate']} language="mr" />
    );
    expect(getByText(/दगडूशेठ हलवाई गणपती/)).toBeTruthy();
    expect(getByText('सर्वात स्वस्त')).toBeTruthy();
  });

  it('renders and scrolls a 30-card FlatList smoothly', async () => {
    const thirtyCards: Recommendation[] = Array.from({ length: 30 }, (_, idx) =>
      makeRecommendation(idx + 1, idx % 3 === 0 ? 'Low' : idx % 3 === 1 ? 'Medium' : 'High', true)
    );

    const start = Date.now();
    const { getByTestId } = await render(
      <FlatList
        testID="perf-flatlist"
        data={thirtyCards}
        keyExtractor={(item) => item.journey.journey_id}
        initialNumToRender={10}
        maxToRenderPerBatch={10}
        windowSize={5}
        renderItem={({ item }) => (
          <JourneyCard recommendation={item} warnings={['crowd_is_estimate']} />
        )}
      />
    );

    fireEvent.scroll(getByTestId('perf-flatlist'), {
      nativeEvent: {
        contentOffset: { y: 1200, x: 0 },
        contentSize: { height: 6000, width: 400 },
        layoutMeasurement: { height: 800, width: 400 },
      },
    });
    const elapsedMs = Date.now() - start;
    expect(elapsedMs).toBeLessThan(2500);
  });
});

