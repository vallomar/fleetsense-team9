# FleetSense findings report

Team No 9. Data: NYC yellow-taxi trips, 2025, accepted records only (35,759,618 of 48,722,602). Six charts below are in reports/. Live dashboard: https://fleetsense-team9.streamlit.app/

## Charts

1. reports/month.png: trips and revenue by month
2. reports/weekday.png: trips by weekday
3. reports/hour.png: trips by hour of day
4. reports/top_zones.png: busiest pickup zones
5. reports/bottom_zones.png: quietest pickup zones
6. reports/charges.png: revenue with and without tolls and surcharges

## What the data shows

- Demand is highest in the late afternoon. Hour 18 is the busiest (2,563,564 trips). Hours 16 to 19 carry 27.1% of all accepted trips. Hours 2 to 5 are the quietest.
- Pickup demand is concentrated. The ten busiest zones hold 40.4% of trips, out of 262 zones. JFK Airport is first with 1,911,208 trips and $155.9M of passenger revenue, far more revenue per trip than the next zones (Upper East Side South 1,859,727 trips, $39.1M; Midtown Center 1,761,888 trips, $46.4M).
- Tolls and surcharges are $219.7M of $1,061.0M passenger revenue (20.7%). They matter for the CR-1 view, and the with and without figures reconcile to the cent in every zone.
- Revenue per month follows trips: May ($98.7M) and October ($101.1M) are the high months, February ($74.3M) is the lowest.
- Three zones have no accepted trips.

## Three recommendations

1. Get a booking-channel field before reporting the hospital and street split. The yellow-taxi data cannot answer the client rule: every record is "unknown". Ask Harbourline dispatch for booking-channel data (or a dispatch export) and plug it into the existing data model. The model, tests and dashboard columns already exist.
2. Agree the missing-money policy with the data owner. 26.6% of rows are quarantined and 89.6% of those have missing or non-finite money fields. Until the policy is agreed, report trip and revenue figures as accepted records only, as the dashboard does.
3. Plan from the hourly and zone pattern, not from city averages. Check Harbourline's own trip times and pickup zones for the same afternoon peak and the same concentration before using these NYC numbers for staffing. NYC data does not describe the Newark fleet.

## Limits

Accepted records only. Revenue is passenger charges including recorded tax and card tips, no cash tips, not operator earnings. Zone is pickup zone. No claim is made about Harbourline's fleet size or clinical demand.
