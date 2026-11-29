import time

# NHS IDE highlighting test

def main():
    name = "NHS Desktop"
    version = 1.0

    print(f"Welcome to {name}")
    print(f"Version: {version}")

    for i in range(5):
     	print(f"Starting in {5 - i}...")
        time.sleep(1)

if __name__ == "__main__":
    main()
