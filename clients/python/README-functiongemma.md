# Local FunctionGemma example

Run this with a disposable Healthcare InSilico instance, a synthetic retrieval task and its environment key. Use the pinned `google/functiongemma-270m-it` snapshot at revision `39eccb091651513a5dfb56892d3714c1b5b8276c`. The weight file should match SHA-256 `af4f8a7c4c5eb82291759fd828720c7bcfcb92a5274556d13dde3caccf5f427b`. The reference environment used Python 3.12, PyTorch 2.10.0 CPU and Transformers 5.15.0.

```python
from functiongemma_example import execute_one, load_checkpoint, propose

# Supply a HospitalEnv client pointing to your loopback simulator.
# synthetic_task_id, synthetic_patient_id and prompt identify your own fixture.
processor, model = load_checkpoint(local_snapshot)
episode = client.reset(task_id=synthetic_task_id, budgets={"maxSteps": 1, "maxWallMs": 12000})
try:
    output, input_tokens, output_tokens = propose(processor, model, prompt)
    result = execute_one(client, episode, output, scoped_patient=synthetic_patient_id)
finally:
    client.close(episode["episodeId"])
```

The adapter accepts one native function call and validates the argument, the offered read tool and the synthetic patient scope before forwarding it. A plain-text completion produces no action. The existing simulator retains authority over the request. The example requires the Env API and supports Patient demographics and Observation searches by code.
