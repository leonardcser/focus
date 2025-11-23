# Focus

A simple macOS productivity tool that helps you focus by blocking distracting
websites and hiding specified applications for a set duration.

## Installation

Install dependencies with [uv](https://docs.astral.sh/uv/):

```bash
uv sync
```

## Configuration

Create a `config.yaml` file in the project root by copying the example:

```bash
cp config.yaml.example config.yaml
```

Then edit `config.yaml` to specify which apps and URLs you want to block during focus sessions.

## Usage

Run a focus session for a specified duration (in minutes):

```bash
./focus <duration>
```

Example - 25 minute focus session:

```bash
./focus 25
```

For hard mode (suppresses interrupts, quits Activity Monitor, hides process):

```bash
./focus 25 --hard
```

Note: The script will request your sudo password at the start.

To check the status of a running focus session:

```bash
./focus status
```

To end a focus session early (not available in hard mode):

```bash
./focus end
```

The tool will:

- Block websites listed in `config.yaml`
- Hide applications listed in `config.yaml`
- Monitor and restore firewall rules if disabled
- Run for the specified duration
- Send macOS notifications when starting and ending
- Automatically restore your system when complete
