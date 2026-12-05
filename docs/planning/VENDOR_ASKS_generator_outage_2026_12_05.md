# Generator overload at outage transfer: asks for Nomic, the Enphase installer, and Enphase support

Prepared 2026-12-05. Card: GENERATOR-OVERLOAD-OUTAGE-1. All times are US Central (CST).

## The problem in one paragraph

When the grid fails, the Enphase IQ System Controller wire-starts our Generac 22 kW standby generator (model
G0072350). On two real outages the Generac tripped on **E2100 Overload** about one minute after starting and then
stayed faulted. The house was drawing only about 4-5 kW at the time, measured at the circuit level by SPAN and
Emporia. The trips happened with the battery low (15%, 38%). The one clean run happened with it high (83%).

## Evidence

| Start (CST) | How started | Battery SOC | Solar | Result |
|---|---|---|---|---|
| 11-04 12:31 | Enphase wire start | ~83% | 14.6 kW | Ran 11 min, no fault |
| 11-16 09:05 | Enphase wire start | ~15% | 1.8 kW | E2100 Overload within ~1 min |
| 12-04 10:37 | Enphase wire start | 38% | 10.5 kW | E2100 Overload at 10:38 |

12-01 events (E1501 RPM sensor / fuel, stop-start cycles, another E2100) were Nomic maintenance and testing, so
they are excluded.

What our monitoring shows on 12-04:
- **House load was low.** About 4 kW before the outage. During the outage, branch circuits drew about 5 kW (SPAN
  left and right panels, Emporia subpanel 0.5-1.7 kW). Both EV chargers were off.
- **No meter saw the trip minute.** All monitoring went offline from 10:37 to 10:41 because our network dropped at
  the transfer. A UPS battery issue on our side is being fixed separately.
- **Enphase's numbers after the trip don't make physical sense.** From 10:41 to 11:01 Enphase reported about 20 kW
  "consumed" and about 9 kW "generated", flat, although the Generac had stopped on alarm at 10:38. So Enphase's
  generator reading was wrong for that whole period.
- **Island voltage ran low.** On battery/island the house ran at about 110 V per leg (about 220 V across both
  legs), against 125/250 V on grid, from 10:38 until the grid came back at 10:57. Enphase reconnected about 11:03.
- **Generator settings in the Enphase Installer App:**
  - Max Continuous Gen Amps 64 A
  - Max Generator Efficiency Set Point 80%; Min 40%
  - Nameplate 22.0 kW
  - Standby type, 2-wire start, auto start
  - Warm-up 20 min; cool-down 20 min

Enphase's generator tech brief (TEB-00003-2.0) says the gateway "will ensure that the system does not draw more
than the generator nameplate rating and keeps generator usage below the maximum continuous generator current". With
64 A that caps the draw at about 15.4 kW, below what a 22 kW Generac makes on natural gas (about 19.5 kW). So the
overload is probably a transfer-moment event, or a generator problem, not a steady-state overload.

---

## 1. For Nomic Power (Generac dealer)

Please:

1. **Clear the E2100 fault.** The generator is in "Service required" and will not run in the next outage until it
   is cleared.
2. **Pull the controller's alarm log** for 11-16 and 12-04. Use the controller's real local time; the Mobile Link
   app shows these events about 9 hours off. If the log records them, send us:
   - load in kW or amps at the moment of each E2100;
   - output voltage and frequency;
   - RPM.
3. **Check the gas supply under load.** Check line and regulator pressure at full load on natural gas, since the
   unit logged E1501 ("verify fuel supply") during the 12-01 testing. A gas supply that sags can make a modest load
   look like an overload.
4. **Load-test the unit** to about 15-17 kW on natural gas (a load bank, or house load plus battery charging). The
   question is whether it holds its natural-gas rating.
5. **Answer one question:** when the Enphase system wire-starts the Generac, how much load does the generator
   carry in its first minute? Is it unloaded during Enphase's 20-minute warm-up, or does it take load immediately?
   If it is unloaded and still trips at one minute, the generator itself is suspect.
6. **Run a supervised test outage with us**, with the battery **below about 40%**. Low battery is the condition
   for both real trips. Watch the controller's load reading through the first 2-3 minutes after transfer.

---

## 2. For the Enphase installer

Subject: Generator overload at transfer: please review the generator configuration

Hello,

Our Generac 22 kW (natural gas), integrated through the IQ System Controller, has tripped on E2100 Overload about
one minute after an Enphase wire start, on 11-16 and 12-04. Both times the battery was low (15% and 38%), and the
house load was only about 4-5 kW (circuit-level metering). A start at 83% battery ran fine. Could you review the
generator configuration with us?

1. **Rating basis.** The nameplate is set to 22.0 kW. That is the propane rating; on natural gas this unit is about
   19.5 kW. With Max Continuous Gen Amps at 64 A, the cap should be about 15.4 kW, which is fine if it is enforced
   from the first second. Is it, or can battery charging step up to full rate at connection before the limit takes
   hold?
2. **Warm-up period (20 min).** Does the system hold the generator unloaded during warm-up, or does it start
   carrying loads and battery charging immediately?
3. **Efficiency set points (80% / 40%).** What exactly are these percentages of? Would lowering the max to about
   60% reduce charging demand from the generator?
4. **Generator meter / CT.** After the generator stopped on alarm at 10:38 on 12-04, the Enphase app kept showing
   about 9 kW "generated" until 11:01. Please check that the generator CTs are installed, oriented and configured
   correctly, and that the generator meter is enabled.
5. **Island voltage.** On battery the house ran at about 110 V per leg (220 V across both legs) for about 20
   minutes. Is that expected for this system?
6. **Charge ramp.** Is there a setting to ramp or limit battery charging from the generator at start (a separate
   charge limit or a soft start)?

We are also asking Enphase support for the event log of both trips and are happy to do a supervised test outage
at low battery.

Thank you.

---

## 3. For Enphase support (ticket text)

Subject: Generator overload (Generac E2100) about one minute after wire start; phantom generator reading afterwards

System: IQ System Controller with IQ Batteries (about 40 kWh) and IQ8 PV (about 12-14 kW AC), plus a Generac 22 kW
standby (natural gas) on the generator port, 2-wire auto start. Installer App settings: Max Continuous Gen Amps
64 A, efficiency set points 80% / 40%, nameplate 22.0 kW, warm-up and cool-down 20 min each.

Issue: on 2026-11-16 at about 09:05 and 2026-12-04 at about 10:37 (Central), the system wire-started the generator
during a grid outage. The Generac tripped on E2100 Overload about one minute later both times. House load was
about 4-5 kW. Battery SOC was 15% and 38%. A start at 83% SOC on 11-04 ran normally.

Please:
1. Export the system event log for 2026-12-04 10:30-11:10 and 2026-11-16 09:00-09:20 Central. We want any
   HighLoad, generator-state or charge-rate events, and the commanded battery charge power around generator
   connection.
2. Confirm whether the gateway enforces the generator current cap from the instant of connection, or only after it
   ramps up. Also confirm whether the warm-up period keeps the generator unloaded.
3. Explain why the app showed about 9 kW generated and about 20 kW consumed from 10:41 to 11:01 on 12-04, after the
   generator had stopped on alarm at 10:38. Is the generator meter misconfigured?
4. Advise on the island voltage of about 110 V per leg (220 V) on battery during that outage.
5. Recommend settings that keep battery charging from the generator available but within what a 22 kW
   natural-gas standby unit can take at start.
