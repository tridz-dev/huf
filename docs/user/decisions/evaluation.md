# Evaluation

Evaluation tells you how accurate a policy is on cases where you know the right
answer.

## Eval sets

An eval set is a list of cases for one policy. Each case has:

- the state the policy sees,
- the candidates, if the policy picks from a list Huf supplies,
- the expected answer for each question,
- optional tags and a weight.

Create an eval set from **Decisions > Evaluation**. You can import cases from
CSV, or build them from real calls. Use **Label from calls** to start from
recorded calls. Check each label before you save it. A wrong label makes the
metrics wrong.

The demo set `Demo: ticket routing` has five hand-labelled cases. It exists to
show the report. Replace it with real cases before you trust the numbers.

## Runs

Start a run by choosing an eval set, one or more deployments, and optionally a
policy version. Each case is decided once per deployment. Runs do not change
live data. Calls made during a run are tagged with the run.

## Reading the report

- **Accuracy** per question, per deployment.
- **Per-tag breakdown**, so you can see which kinds of case fail.
- **Compare** two runs side by side to see which cases changed.

A higher accuracy on a small set is not proof. Look at the failing cases
before you decide.

## Unverified

- Metric names and the compare layout are from the contract. Confirm them
  against the merged report.
