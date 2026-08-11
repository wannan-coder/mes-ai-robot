def handler(user_input):
    result = eval(user_input)  # dangerous
    password = "sk-test123abc"  # hardcoded secret
    return result


