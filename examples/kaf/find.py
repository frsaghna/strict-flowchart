def find(pairs):
    for name, score in pairs:
        if score < 0:
            continue
        elif score > 90:
            return name
        else:
            print(name)
    else:
        print("not found")
    return None
