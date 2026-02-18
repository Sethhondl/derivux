# Welcome to Derivux

Derivux is your AI-powered engineering assistant for MATLAB and Simulink. It understands mechanical engineering, control systems, and signal processing—so you can describe what you want to accomplish in plain English.

## Getting Started

### Just Ask Naturally

You don't need special commands or syntax. Derivux automatically detects what you're working on:

- **"Design a PID controller for my system"** → routes to controls specialist
- **"Filter the noise from my signal"** → routes to signals specialist
- **"Compare my model to the experimental data"** → starts model validation workflow
- **"What are the natural frequencies of my system?"** → routes to mechanics specialist

### Your Workspace is Understood

Derivux can see your MATLAB workspace. If you have:
- A transfer function `G` → it knows you might want to design a controller
- A time vector `t` and signal `y` → it knows you might want to filter or analyze
- A Simulink model open → it can query and modify the model

### Specialized Agents

For direct access to specialists, use:

| Command | Agent | Expertise |
|---------|-------|-----------|
| `/controls` | Controls | PID tuning, stability analysis, Bode plots |
| `/signals` | Signals | FFT, filtering, spectral analysis |
| `/mechanics` | Mechanics | Vibration, dynamics, modal analysis |
| `/data` | Data | Curve fitting, statistics, visualization |
| `/simulink` | Simulink | Model design and modification |

Or use @mentions: `@controls help me tune this controller`

### Interactive Workflows

Some tasks trigger guided workflows with step-by-step assistance:

- **"Validate my model"** → Model Validation Workflow
- **"Design a filter"** → Filter Design Workflow
- **"Tune my PID"** → PID Controller Design Workflow

These workflows break down complex tasks into manageable steps with automatic verification.

## Tips for Best Results

1. **Be specific about what you have**: "I have a 2nd-order plant with a time constant of 0.5 seconds"

2. **State your goals**: "I need less than 10% overshoot and settling time under 2 seconds"

3. **Let it see your work**: Load your data into MATLAB variables before asking for help

4. **Trust the verification**: When Derivux warns about stability margins or Nyquist limits, pay attention—these are critical safety checks

## Example Session

```
You: I have a DC motor transfer function. Help me design a controller.

Derivux: I see you want to design a controller. Let me ask a few questions
to understand your requirements...

[Shows options for response speed, overshoot limits, etc.]

You: [Selects "Balanced performance"]

Derivux: I've designed a PID controller. Here's the step response
and stability analysis...

[Shows Bode plot with margins, step response]

The gain margin is 8.2 dB and phase margin is 52°. Both exceed the
recommended minimums. Would you like to adjust for faster response
or accept this design?
```

## Need Help?

- Type your question naturally—Derivux will figure out what you need
- Use `/help` for command reference
- The specialists are always available via `/controls`, `/signals`, etc.

Happy engineering! 🔧
