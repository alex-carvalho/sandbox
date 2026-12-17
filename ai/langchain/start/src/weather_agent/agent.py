from langchain.agents import create_agent


def get_weather(city: str) -> str:
    """Get weather for a given city."""
    return f"It's sunny in {city} and temperature 32F!"


def main() -> None:
    agent = create_agent(
        model="openrouter:anthropic/claude-haiku-5-5",
        tools=[get_weather],
        system_prompt="You are a helpful assistant",
    )

    result = agent.invoke(
        {
            "messages": [
                {"role": "user", "content": "What's the weather in San Francisco?"}
            ]
        }
    )
    print(result["messages"][-1].content_blocks)


if __name__ == "__main__":
    main()
