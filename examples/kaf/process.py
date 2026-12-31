def process(batches, limit):
    total = 0
    for batch in batches:
        i = 0
        while i < len(batch):
            value = batch[i]
            i += 1
            if value < 0:
                continue
            elif value == 0:
                break
            total += value
            if total > limit:
                return "over"
        else:
            print("batch complete")
        print(total)
    else:
        print("all done")

    while True:
        cmd = input()
        if cmd == "q":
            break
        if cmd != "p":
            continue
        print(total)

    return total
    print("unreachable")
