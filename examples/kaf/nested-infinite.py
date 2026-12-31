for i in range(3):
    while True:
        x = int(input())
        if x == 0:
            break
        if x < 0:
            continue
        print(x)
    print(i)

while True:
    print("running")

print("unreachable")
