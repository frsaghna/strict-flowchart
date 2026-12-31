total = 0
count = 0

while True:
    value = int(input("Enter a value (0 to stop): "))
    if value == 0:
        break
    if value < 0:
        print("Invalid value")
        continue
    total += value
    count += 1

if count > 0:
    print(total / count)
else:
    print("No data")
