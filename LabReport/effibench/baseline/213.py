# GPT-authored straightforward educational baseline; not a blind model sample.
class Solution:
    def rob(self, nums):
        def linear(values):
            dp=[0]*(len(values)+1)
            if values:
                dp[1]=values[0]
            for i in range(2,len(values)+1):
                dp[i]=max(dp[i-1],dp[i-2]+values[i-1])
            return dp[-1]
        if len(nums)==1:
            return nums[0]
        return max(linear(nums[:-1]),linear(nums[1:]))
